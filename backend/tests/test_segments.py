"""Tramos: detección de pasadas, clasificación abierta y anónima, privacidad, creación, avisos y automáticos."""

from datetime import UTC, datetime

import pytest
from sqlmodel import select

from app.models import ActivityStream, Block, Segment, SegmentEffort
from app.services import modules, segments
from tests.social_fixtures import add_activity, auth, befriend, make_user, pushes  # noqa: F401

DEG = 1 / 111_195.0  # grados de latitud por metro


def run(session, user, path_m: list[float], speed: float = 4.0, sport: str = "running", lon_shift=None, **extra):
    """
    Actividad cuya pista recorre la recta norte desde (40, -3) pasando por las distancias de `path_m`
    (p. ej. [0, 3000] o [0, 2000, 0, 2000] para ida, vuelta e ida), un punto cada 10 m, a `speed` m/s.
    `lon_shift(d)` desplaza al este (en metros) el punto que está a `d` metros del origen.
    """
    pts: list[float] = []
    for a, b in zip(path_m, path_m[1:], strict=False):
        step = 10 if b > a else -10
        pts.extend(range(int(a), int(b), step))
    pts.append(path_m[-1])
    lats = [40 + d * DEG for d in pts]
    lons = [-3.0 + ((lon_shift(d) if lon_shift else 0) * DEG / 0.766) for d in pts]  # cos(40º) ≈ 0.766
    dist = [i * 10.0 for i in range(len(pts))]
    time = [d / speed for d in dist]
    a = add_activity(session, user, distance_m=dist[-1], duration_s=time[-1], sport=sport, **extra)
    for ch, values in (("lat", lats), ("lon", lons), ("distance", dist), ("time", time), ("hr", [150.0] * len(pts))):
        session.add(ActivityStream(activity_id=a.id, channel=ch, values=values))
    session.commit()
    return a


def make_segment(session, creator, start_m=1000, end_m=2000, name="Recta del río") -> Segment:
    source = run(session, creator, [0, 3000])
    return segments.create(session, creator.id, name, source.id, None, start_m, end_m)


@pytest.fixture(autouse=True)
def _sin_cola(monkeypatch) -> list[int]:
    """La búsqueda de pasadas del resto de personas va a Celery: aquí solo se anota."""
    from app.tasks import segments as tasks

    queued: list[int] = []
    monkeypatch.setattr(tasks.backfill_task, "delay", lambda sid: queued.append(sid))
    return queued


@pytest.fixture
def yo(session):
    return make_user(session, "yo", "Yo")


# ─── Detección ───────────────────────────────────────────────────────────────


def test_crear_tramo_cuando_tiene_pasadas_propias_entonces_las_encuentra_con_su_tiempo(session, yo):
    seg = make_segment(session, yo)
    efforts = session.exec(select(SegmentEffort).where(SegmentEffort.segment_id == seg.id)).all()
    assert len(efforts) == 1
    assert efforts[0].elapsed_s == pytest.approx(250, abs=3)  # 1000 m a 4 m/s
    assert efforts[0].avg_hr == 150
    assert 990 <= seg.distance_m <= 1010


def test_match_cuando_se_desvia_en_medio_entonces_no_cuenta(session, yo):
    seg = make_segment(session, yo)
    desvio = run(session, yo, [0, 3000], lon_shift=lambda d: 250 if 1300 < d < 1700 else 0)
    assert segments.match_activity(session, desvio, [seg]) == []


def test_match_cuando_pasa_dos_veces_en_el_mismo_sentido_entonces_dos_pasadas(session, yo):
    seg = make_segment(session, yo)
    vueltas = run(session, yo, [0, 2200, 0, 2200])
    assert len(segments.match_activity(session, vueltas, [seg])) == 2


def test_match_cuando_va_en_sentido_contrario_entonces_no_cuenta(session, yo):
    seg = make_segment(session, yo)
    al_reves = run(session, yo, [3000, 0])
    assert segments.match_activity(session, al_reves, [seg]) == []


def test_match_cuando_velocidad_imposible_o_manual_o_bici_entonces_no_cuenta(session, yo):
    seg = make_segment(session, yo)
    assert segments.match_activity(session, run(session, yo, [0, 3000], speed=40), [seg]) == []
    assert segments.match_activity(session, run(session, yo, [0, 3000], source="manual"), [seg]) == []
    assert segments.match_activity(session, run(session, yo, [0, 3000], sport="cycling"), [seg]) == []


def test_match_new_cuando_llega_una_actividad_entonces_busca_tramos_por_su_zona(session, yo):
    seg = make_segment(session, yo)
    before = datetime.now(UTC)
    run(session, yo, [0, 3000], speed=5)
    assert segments.match_new(session, yo.id, before) == 1
    best = min(session.exec(select(SegmentEffort.elapsed_s).where(SegmentEffort.segment_id == seg.id)).all())
    assert best == pytest.approx(200, abs=3)


# ─── Clasificación ───────────────────────────────────────────────────────────


@pytest.fixture
def board_people(session, yo):
    """Yo (250 s, sin consentimiento), amiga (220 s, sin consentimiento), Luis público (200 s),
    Eva sin consentimiento (180 s), Pau con consentimiento pero «Solo yo» (170 s)."""
    seg = make_segment(session, yo)
    amiga = make_user(session, "amiga", "Amiga")
    luis = make_user(session, "luis", "Luis", segments_public=True)
    eva = make_user(session, "eva", "Eva")
    pau = make_user(session, "pau", "Pau", segments_public=True)
    befriend(session, yo, amiga)
    for person, speed, vis in ((amiga, 1000 / 220, None), (luis, 5.0, None), (eva, 1000 / 180, None),
                               (pau, 1000 / 170, "private")):  # fmt: skip
        segments.match_activity(session, run(session, person, [0, 3000], speed=speed, visibility=vis), [seg])
    return seg, {"amiga": amiga, "luis": luis, "eva": eva, "pau": pau}


def test_clasificacion_cuando_hay_amigos_y_desconocidos_entonces_amigos_con_nombre_y_resto_con_alias(
    session, client, yo, board_people
):
    seg, people = board_people
    res = client.get(f"/api/v1/segments/{seg.id}/leaderboard", headers=auth(yo))
    assert res.status_code == 200
    data = res.json()
    assert data["total"] == 3  # Luis (público), Amiga (la sigo) y yo. Eva y Pau no.
    assert [round(e["elapsed_s"]) for e in data["top"]] == [200, 220, 250]
    luis, amiga, me = data["top"]
    assert luis["person"] is None and luis["alias"].startswith("Atleta ")
    assert amiga["person"]["display_name"] == "Amiga" and amiga["alias"] is None
    assert me["is_me"] and me["rank"] == 3 and data["me"]["rank"] == 3
    assert data["percentile"] == 100 and data["me_public"] is False
    assert data["friends"] == [amiga]
    assert "avg_hr" not in str(data) and "activity_id" not in str(data)
    # El alias es estable para quien mira.
    again = client.get(f"/api/v1/segments/{seg.id}/leaderboard", headers=auth(yo)).json()
    assert again["top"][0]["alias"] == luis["alias"]


def test_clasificacion_cuando_solo_amigos_o_bloqueo_entonces_se_filtra(session, client, yo, board_people):
    seg, people = board_people
    friends = client.get(f"/api/v1/segments/{seg.id}/leaderboard?scope=friends", headers=auth(yo)).json()
    assert friends["total"] == 2
    session.add(Block(blocker_id=people["luis"].id, blocked_id=yo.id))
    session.commit()
    data = client.get(f"/api/v1/segments/{seg.id}/leaderboard", headers=auth(yo)).json()
    assert data["total"] == 2 and data["me"]["rank"] == 2


def test_clasificacion_cuando_varias_pasadas_entonces_solo_la_mejor(session, client, yo):
    seg = make_segment(session, yo)
    segments.match_activity(session, run(session, yo, [0, 3000], speed=5), [seg])
    data = client.get(f"/api/v1/segments/{seg.id}/leaderboard", headers=auth(yo)).json()
    assert data["total"] == 1 and round(data["me"]["elapsed_s"]) == 200


def test_tramos_de_actividad_cuando_lo_ve_un_amigo_entonces_sin_fc(session, client, yo, board_people):
    seg, people = board_people
    befriend(session, people["amiga"], yo)
    act = session.exec(select(SegmentEffort).where(SegmentEffort.user_id == yo.id)).first().activity_id
    mine = client.get(f"/api/v1/activities/{act}/segments", headers=auth(yo)).json()
    assert mine[0]["avg_hr"] == 150 and mine[0]["is_pr"] and mine[0]["rank"] == 2 and mine[0]["total"] == 2
    theirs = client.get(f"/api/v1/activities/{act}/segments", headers=auth(people["amiga"])).json()
    assert theirs[0]["avg_hr"] is None
    stranger = client.get(f"/api/v1/activities/{act}/segments", headers=auth(people["luis"]))
    assert stranger.status_code == 404


# ─── Crear, privacidad y moderación ──────────────────────────────────────────


def test_crear_cuando_inicio_en_zona_oculta_o_longitud_mala_entonces_400(session, client, yo):
    source = run(session, yo, [0, 3000])
    body = {"activity_id": source.id, "start_m": 100, "end_m": 1500, "name": "Salida de casa"}
    res = client.post("/api/v1/segments", json=body, headers=auth(yo))
    assert res.status_code == 400 and res.json()["error"]["code"] == "PRIVATE_ZONE"
    res = client.post("/api/v1/segments", json={**body, "start_m": 1000, "end_m": 1100}, headers=auth(yo))
    assert res.json()["error"]["code"] == "BAD_LENGTH"


def test_crear_cuando_ya_existe_entonces_409_y_preview_lo_avisa(session, client, yo):
    seg = make_segment(session, yo)
    source = run(session, yo, [0, 3000])
    body = {"activity_id": source.id, "start_m": 1005, "end_m": 2003}
    preview = client.post("/api/v1/segments/preview", json=body, headers=auth(yo)).json()
    assert preview["duplicate"]["id"] == seg.id
    res = client.post("/api/v1/segments", json={**body, "name": "Otra vez"}, headers=auth(yo))
    assert res.status_code == 409 and res.json()["error"]["code"] == "SEGMENT_EXISTS"


def test_crear_cuando_actividad_ajena_entonces_404(session, client, yo):
    other = make_user(session, "otro")
    source = run(session, other, [0, 3000])
    res = client.post("/api/v1/segments", headers=auth(yo),
                      json={"activity_id": source.id, "start_m": 1000, "end_m": 2000, "name": "Ajeno"})  # fmt: skip
    assert res.status_code == 404


def test_denuncias_cuando_tres_personas_entonces_se_oculta(session, client, yo):
    seg = make_segment(session, yo)
    for h in ("d1", "d2", "d3"):
        res = client.post(f"/api/v1/segments/{seg.id}/report", json={"reason": "Peligroso"},
                          headers=auth(make_user(session, h)))  # fmt: skip
        assert res.status_code == 204
    assert client.get(f"/api/v1/segments/{seg.id}", headers=auth(yo)).status_code == 404


def test_explorar_cuando_bbox_entonces_lista_con_mi_mejor_tiempo(session, client, yo):
    seg = make_segment(session, yo)
    res = client.get("/api/v1/segments?bbox=39.9,-3.1,40.1,-2.9", headers=auth(yo)).json()
    assert [s["id"] for s in res] == [seg.id] and res[0]["mine"] and round(res[0]["my_best_s"]) == 250
    assert client.get("/api/v1/segments?bbox=41,-3.1,41.1,-2.9", headers=auth(yo)).json() == []


def test_tramos_cuando_modulo_apagado_entonces_404(session, client, yo):
    modules.set_modules(session, {"social": False}, None)
    assert client.get("/api/v1/segments/mine", headers=auth(yo)).status_code == 404


def test_consentimiento_cuando_se_activa_en_el_perfil_entonces_se_guarda(session, client, yo):
    body = {"display_name": "Yo", "handle": "yo_mismo", "segments_public": True}
    assert client.put("/api/v1/social/me", json=body, headers=auth(yo)).json()["segments_public"] is True


# ─── Avisos y automáticos ────────────────────────────────────────────────────


def test_aviso_cuando_alguien_te_quita_el_primer_puesto_entonces_push(session, yo, pushes):  # noqa: F811
    seg = make_segment(session, yo)
    rey = make_user(session, "rey", segments_public=True)
    reto = make_user(session, "reto", segments_public=True)
    segments.match_activity(session, run(session, rey, [0, 3000], speed=5), [seg])
    assert pushes == []
    segments.match_activity(session, run(session, reto, [0, 3000], speed=6), [seg])
    assert [p["user_id"] for p in pushes] == [rey.id]
    assert "1º puesto" in pushes[0]["title"]


@pytest.mark.parametrize(("people", "created"), [(4, 0), (5, 1)])
def test_recorridos_populares_cuando_cinco_personas_entonces_tramo_automatico(session, people, created):
    for i in range(people):
        run(session, make_user(session, f"p{i}", segments_public=True), [0, 3000])
    assert segments.popular_segments(session) == created
    autos = session.exec(select(Segment).where(Segment.source == "auto")).all()
    assert len(autos) == created
    if created:
        assert autos[0].creator_id is None and 2300 < autos[0].distance_m < 2500
        assert len(session.exec(select(SegmentEffort)).all()) == people
