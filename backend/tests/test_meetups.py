"""Quedadas (visibilidad, plazas, enlazar actividades, avisos) y retos de grupo (progreso, hitos y cierre)."""

from datetime import UTC, datetime, time, timedelta

import pytest
from sqlmodel import select

from app.models import Achievement, GroupChallenge, MeetupAttendee
from app.services import group_challenges, meetups, modules, segments
from app.services.social import TZ, today_local
from tests.social_fixtures import add_activity, auth, befriend, make_user, pushes  # noqa: F401
from tests.test_segments import _sin_cola, run  # noqa: F401

MEET = "/api/v1/social/meetups"
GROUP = "/api/v1/social/group-challenges"


@pytest.fixture
def gente(session):
    """Organizadora (Org), Ana y Luis la siguen; Eva no; Org sigue a Ana (para ver su nombre)."""
    org = make_user(session, "org", "Org")
    ana = make_user(session, "ana", "Ana")
    luis = make_user(session, "luis", "Luis")
    eva = make_user(session, "eva", "Eva")
    befriend(session, ana, org)
    befriend(session, luis, org)
    befriend(session, org, ana)
    return org, ana, luis, eva


def quedada(client, org, starts_at=None, **extra) -> dict:
    body = {
        "title": "Rodaje del domingo",
        "sport": "running",
        "starts_at": (starts_at or datetime.now(UTC) + timedelta(days=2)).isoformat(),
        "meet_lat": 40.0001234,
        "meet_lon": -3.0004321,
        "place": "Puerta del parque",
        "pace": "5:30 /km",
        **extra,
    }
    res = client.post(MEET, json=body, headers=auth(org))
    assert res.status_code == 201, res.text
    return res.json()


def test_crear_cuando_seguidores_entonces_la_ven_quienes_siguen_y_punto_redondeado(session, client, gente):
    org, ana, _, eva = gente
    m = quedada(client, org)
    assert m["meet_lat"] == 40.0 and m["meet_lon"] == -3.0  # ~100 m, nunca el punto exacto
    assert m["is_organizer"] and m["going"] == 1 and m["my_status"] == "going"
    assert [x["id"] for x in client.get(MEET, headers=auth(ana)).json()["upcoming"]] == [m["id"]]
    assert client.get(MEET, headers=auth(eva)).json()["upcoming"] == []
    assert client.get(f"{MEET}/{m['id']}", headers=auth(eva)).status_code == 404


def test_crear_cuando_solo_invitados_entonces_avisa_y_no_la_ven_los_demas(session, client, gente, pushes):  # noqa: F811
    org, ana, luis, eva = gente
    m = quedada(client, org, visibility="invited", invitees=[ana.id])
    assert [p["user_id"] for p in pushes] == [ana.id]
    assert client.get(f"{MEET}/{m['id']}", headers=auth(ana)).json()["my_status"] == "invited"
    assert client.get(f"{MEET}/{m['id']}", headers=auth(luis)).status_code == 404
    # Solo se puede invitar a quien te sigue.
    res = client.post(MEET, json={"title": "X otra", "sport": "running", "starts_at": m["starts_at"],
                                  "meet_lat": 40, "meet_lon": -3, "invitees": [eva.id]}, headers=auth(org))  # fmt: skip
    assert res.status_code == 400 and res.json()["error"]["code"] == "BAD_INVITE"


def test_crear_cuando_fecha_pasada_entonces_400(session, client, gente):
    org, *_ = gente
    body = {"title": "Ayer", "sport": "running", "starts_at": (datetime.now(UTC) - timedelta(hours=1)).isoformat(),
            "meet_lat": 40, "meet_lon": -3}  # fmt: skip
    res = client.post(MEET, json=body, headers=auth(org))
    assert res.status_code == 400 and res.json()["error"]["code"] == "BAD_DATE"


def test_apuntarse_cuando_plazas_llenas_entonces_409_y_asistentes_sin_nombre_si_no_los_sigo(
    session,
    client,
    gente,
    pushes,  # noqa: F811
):
    org, ana, luis, _ = gente
    m = quedada(client, org, capacity=2)
    res = client.post(f"{MEET}/{m['id']}/rsvp", json={"status": "going"}, headers=auth(ana))
    assert res.status_code == 200 and res.json()["going"] == 2
    assert any(p["user_id"] == org.id and "se apunta" in p["body"] for p in pushes)
    res = client.post(f"{MEET}/{m['id']}/rsvp", json={"status": "going"}, headers=auth(luis))
    assert res.status_code == 409 and res.json()["error"]["code"] == "MEETUP_FULL"
    assert client.post(f"{MEET}/{m['id']}/rsvp", json={"status": "maybe"}, headers=auth(luis)).status_code == 200
    # Luis no sigue a Ana: la ve como «otra persona», sin nombre.
    data = client.get(f"{MEET}/{m['id']}", headers=auth(luis)).json()
    names = {a["display_name"] for a in data["attendees"]}
    assert names == {"Org", "Luis"} and data["others"] == 1
    # La organizadora no puede apuntarse ni borrarse: cancela.
    assert client.post(f"{MEET}/{m['id']}/rsvp", json={"status": "no"}, headers=auth(org)).status_code == 409


def test_cancelar_cuando_organiza_entonces_avisa_a_los_apuntados(session, client, gente, pushes):  # noqa: F811
    org, ana, luis, _ = gente
    m = quedada(client, org)
    client.post(f"{MEET}/{m['id']}/rsvp", json={"status": "going"}, headers=auth(ana))
    assert client.post(f"{MEET}/{m['id']}/cancel", headers=auth(ana)).status_code == 403
    pushes.clear()
    data = client.post(f"{MEET}/{m['id']}/cancel", headers=auth(org)).json()
    assert data["status"] == "cancelled"
    assert [p["user_id"] for p in pushes] == [ana.id]


def test_enlazar_cuando_actividad_a_la_hora_y_en_el_sitio_entonces_entrenasteis_juntos(session, client, gente):
    org, ana, luis, _ = gente
    m = quedada(client, org, starts_at=datetime.now(UTC) + timedelta(minutes=10))
    client.post(f"{MEET}/{m['id']}/rsvp", json={"status": "going"}, headers=auth(ana))
    client.post(f"{MEET}/{m['id']}/rsvp", json={"status": "maybe"}, headers=auth(luis))
    start = datetime.now(UTC) + timedelta(minutes=15)
    assert meetups.link_activity(session, run(session, org, [0, 3000], start=start)) == m["id"]
    assert meetups.link_activity(session, run(session, ana, [0, 3000], start=start)) == m["id"]
    # Luis entrena a la hora pero lejos (5 km al este): no se enlaza.
    lejos = run(session, luis, [0, 3000], start=start, lon_shift=lambda d: 5000)
    assert meetups.link_activity(session, lejos) is None
    data = client.get(f"{MEET}/{m['id']}", headers=auth(org)).json()
    assert data["trained_together"] == 2 and data["my_activity_id"] is not None
    # En el feed de Ana sale la quedada en la actividad de Org.
    feed = client.get("/api/v1/social/feed", headers=auth(ana)).json()["items"]
    tagged = [i for i in feed if i["meetup"]]
    assert tagged and tagged[0]["meetup"] == {"id": m["id"], "title": "Rodaje del domingo", "people": 2}


def test_recordatorio_cuando_faltan_menos_de_3_horas_entonces_una_vez(session, client, gente, pushes):  # noqa: F811
    org, ana, *_ = gente
    m = quedada(client, org, starts_at=datetime.now(UTC) + timedelta(hours=2))
    client.post(f"{MEET}/{m['id']}/rsvp", json={"status": "going"}, headers=auth(ana))
    pushes.clear()
    assert meetups.remind(session) == 2
    assert meetups.remind(session) == 0
    assert {p["user_id"] for p in pushes} == {org.id, ana.id}


def test_gpx_cuando_quedada_con_tramo_entonces_descarga(session, client, gente):
    org, ana, *_ = gente
    seg = segments.create(session, org.id, "Recta del río", run(session, org, [0, 3000]).id, None, 1000, 2000)
    m = quedada(client, org, segment_id=seg.id)
    assert m["distance_m"] == pytest.approx(1000, abs=15) and len(m["geometry"]) > 2
    res = client.get(f"{MEET}/{m['id']}/gpx", headers=auth(ana))
    assert res.status_code == 200 and b"<trkpt" in res.content
    sin = quedada(client, org)
    assert client.get(f"{MEET}/{sin['id']}/gpx", headers=auth(ana)).status_code == 404


# ─── Retos de grupo ──────────────────────────────────────────────────────────


@pytest.fixture
def grupo(session):
    """Tres amigos que se siguen mutuamente."""
    a, b, c = (make_user(session, h, h.capitalize()) for h in ("alba", "bea", "carla"))
    for x in (a, b, c):
        for y in (a, b, c):
            if x is not y:
                befriend(session, x, y)
    return a, b, c


def reto_grupo(client, creator, invitees, target=20.0, metric="km") -> dict:
    today = today_local()
    body = {"name": "Diciembre entre todas", "metric": metric, "target": target, "start_date": today.isoformat(),
            "end_date": (today + timedelta(days=10)).isoformat(), "invitees": [u.id for u in invitees]}  # fmt: skip
    res = client.post(GROUP, json=body, headers=auth(creator))
    assert res.status_code == 201, res.text
    return res.json()


def test_grupo_cuando_se_unen_y_suman_entonces_progreso_hitos_y_logro(session, client, grupo, pushes):  # noqa: F811
    a, b, c = grupo
    ch = reto_grupo(client, a, [b, c])
    assert ch["members"] == 1 and {x["status"] for x in ch["contributions"]} == {"joined", "invited"}
    assert {p["user_id"] for p in pushes} == {b.id, c.id}
    client.post(f"{GROUP}/{ch['id']}/join", headers=auth(b))
    client.post(f"{GROUP}/{ch['id']}/decline", headers=auth(c))
    # Nunca antes de hoy a medianoche (Madrid), que es cuando empieza el reto.
    midnight = datetime.combine(today_local(), time(), TZ).astimezone(UTC)
    now = max(datetime.now(UTC) - timedelta(minutes=5), midnight + timedelta(seconds=1))
    add_activity(session, a, start=now, distance_m=6000, visibility="followers")
    add_activity(session, b, start=now, distance_m=5000, visibility="followers")
    add_activity(session, b, start=now, distance_m=9000, visibility="private")  # «Solo yo»: no cuenta
    pushes.clear()
    group_challenges.check_user(session, a.id)
    data = client.get(f"{GROUP}/{ch['id']}", headers=auth(b)).json()
    assert data["total"] == 11 and data["pct"] == 55 and data["members"] == 2
    assert [x["display_name"] for x in data["contributions"]] == ["Alba", "Bea"]
    assert {p["user_id"] for p in pushes} == {a.id, b.id} and "50 %" in pushes[0]["title"]
    group_challenges.check_user(session, a.id)  # sin avisos repetidos
    assert len(pushes) == 2
    add_activity(session, b, start=now, distance_m=10_000, visibility="followers")
    group_challenges.check_user(session, b.id)
    assert session.get(GroupChallenge, ch["id"]).status == "achieved"
    got = session.exec(select(Achievement).where(Achievement.key == f"group:{ch['id']}")).all()
    assert {x.user_id for x in got} == {a.id, b.id}


def test_grupo_cuando_vence_sin_llegar_entonces_fallido(session, client, grupo):
    a, b, _ = grupo
    ch = reto_grupo(client, a, [b], target=100)
    group_challenges.close_all(session, today_local() + timedelta(days=11))
    assert session.get(GroupChallenge, ch["id"]).status == "failed"
    assert client.get(GROUP, headers=auth(a)).json()["finished"][0]["status"] == "failed"


def test_grupo_cuando_invito_a_quien_no_me_sigue_entonces_400(session, client, grupo):
    a, *_ = grupo
    extrana = make_user(session, "extrana", "Extraña")
    today = today_local()
    body = {"name": "Reto", "metric": "km", "target": 10, "start_date": today.isoformat(),
            "end_date": today.isoformat(), "invitees": [extrana.id]}  # fmt: skip
    res = client.post(GROUP, json=body, headers=auth(a))
    assert res.status_code == 400 and res.json()["error"]["code"] == "BAD_INVITE"


def test_grupo_cuando_no_participo_entonces_404_y_solo_el_creador_cancela(session, client, grupo):
    a, b, c = grupo
    ch = reto_grupo(client, a, [b])
    assert client.get(f"{GROUP}/{ch['id']}", headers=auth(c)).status_code == 404
    assert client.post(f"{GROUP}/{ch['id']}/cancel", headers=auth(b)).status_code == 403
    assert client.post(f"{GROUP}/{ch['id']}/cancel", headers=auth(a)).json()["status"] == "cancelled"


def test_quedadas_cuando_modulo_apagado_entonces_404(session, client, gente):
    org, *_ = gente
    modules.set_modules(session, {"social": False}, None)
    assert client.get(MEET, headers=auth(org)).status_code == 404
    assert client.get(GROUP, headers=auth(org)).status_code == 404


def test_attendee_unico_por_persona(session, client, gente):
    org, ana, *_ = gente
    m = quedada(client, org)
    for status in ("going", "maybe", "no"):
        client.post(f"{MEET}/{m['id']}/rsvp", json={"status": status}, headers=auth(ana))
    rows = session.exec(select(MeetupAttendee).where(MeetupAttendee.user_id == ana.id)).all()
    assert len(rows) == 1 and rows[0].status == "no"
