"""Leyenda local, clasificación semanal, tramo de la semana y logros de tramos."""

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlmodel import select

from app.models import Achievement
from app.services import achievements, segment_week, segments
from app.services.social import today_local
from tests.social_fixtures import auth, befriend, make_user, pushes  # noqa: F401
from tests.test_segments import _sin_cola, run  # noqa: F401

MONDAY = segment_week.monday_of(today_local())
BEFORE = datetime(MONDAY.year, MONDAY.month, MONDAY.day, 8, tzinfo=UTC) - timedelta(days=3)  # semana pasada


def this_week(minutes_ago: float = 30) -> datetime:
    """Hace `minutes_ago` minutos, pero nunca antes del lunes a medianoche (Madrid): así no cae en la semana pasada."""
    monday = segment_week._week_start(segment_week.monday_of(today_local()))
    return max(datetime.now(UTC) - timedelta(minutes=minutes_ago), monday + timedelta(seconds=1))


def at(hours_ago: float) -> datetime:
    return datetime.now(UTC) - timedelta(hours=hours_ago)


def segment_at(session, user, start: datetime, east_m: float = 0, name: str = "Recta del río"):
    """Tramo de 1 km sobre una actividad del usuario que empieza en `start` (desplazada `east_m` al este)."""
    a = run(session, user, [0, 3000], start=start, lon_shift=(lambda d: east_m) if east_m else None)
    return segments.create(session, user.id, name, a.id, None, 1000, 2000)


@pytest.fixture
def yo(session):
    return make_user(session, "yo_mismo", "Yo")


# ─── Leyenda local ───────────────────────────────────────────────────────────


def test_leyenda_cuando_alguien_pasa_mas_veces_entonces_sale_con_alias_y_mi_cuenta(session, client, yo):
    seg = segment_at(session, yo, at(30))
    for h in (20, 10):
        segments.match_activity(session, run(session, yo, [0, 3000], start=at(h)), [seg])
    luis = make_user(session, "luis", "Luis", segments_public=True)
    for h in (9, 8, 7, 6):
        segments.match_activity(session, run(session, luis, [0, 3000], start=at(h)), [seg])
    data = client.get(f"/api/v1/segments/{seg.id}/leaderboard", headers=auth(yo)).json()
    assert data["legend"]["count"] == 4 and data["legend"]["is_me"] is False
    assert data["legend"]["person"] is None and data["legend"]["alias"].startswith("Atleta ")
    assert data["my_legend_count"] == 3
    # Si sigo a Luis, sale con nombre.
    befriend(session, yo, luis)
    data = client.get(f"/api/v1/segments/{seg.id}/leaderboard", headers=auth(yo)).json()
    assert data["legend"]["person"]["display_name"] == "Luis"


def test_leyenda_cuando_menos_de_tres_pasadas_o_antiguas_entonces_no_hay(session, client, yo):
    seg = segment_at(session, yo, at(24 * 100))  # hace 100 días: no cuenta
    segments.match_activity(session, run(session, yo, [0, 3000], start=at(5)), [seg])
    segments.match_activity(session, run(session, yo, [0, 3000], start=at(4)), [seg])
    data = client.get(f"/api/v1/segments/{seg.id}/leaderboard", headers=auth(yo)).json()
    assert data["legend"] is None and data["my_legend_count"] == 2
    segments.match_activity(session, run(session, yo, [0, 3000], start=at(3)), [seg])
    data = client.get(f"/api/v1/segments/{seg.id}/leaderboard", headers=auth(yo)).json()
    assert data["legend"]["is_me"] is True
    mine = client.get("/api/v1/segments/mine", headers=auth(yo)).json()
    assert mine[0]["legend_me"] is True


def test_aviso_cuando_ganas_o_pierdes_la_corona_entonces_push(session, yo, pushes):  # noqa: F811
    seg = segment_at(session, yo, at(50))
    rey = make_user(session, "rey", segments_public=True)
    reto = make_user(session, "reto", segments_public=True)
    for h in (10, 9, 8):
        segments.match_activity(session, run(session, rey, [0, 3000], start=at(h)), [seg])
    crowns = [p for p in pushes if "leyenda" in p["title"]]
    assert [p["user_id"] for p in crowns] == [rey.id]
    pushes.clear()
    for h in (7, 6, 5, 4):
        segments.match_activity(session, run(session, reto, [0, 3000], start=at(h)), [seg])
    assert {p["user_id"] for p in pushes if "leyenda" in p["title"]} == {reto.id}
    assert [p["user_id"] for p in pushes if "corona" in p["title"]] == [rey.id]


# ─── Semana ──────────────────────────────────────────────────────────────────


def test_clasificacion_semanal_cuando_pasada_de_la_semana_pasada_entonces_no_cuenta(session, client, yo):
    seg = segment_at(session, yo, BEFORE)
    res = client.get(f"/api/v1/segments/{seg.id}/leaderboard?period=week", headers=auth(yo)).json()
    assert res["period"] == "week" and res["total"] == 0
    segments.match_activity(session, run(session, yo, [0, 3000], start=this_week()),
                            [seg])  # fmt: skip
    res = client.get(f"/api/v1/segments/{seg.id}/leaderboard?period=week", headers=auth(yo)).json()
    assert res["total"] == 1


def test_tramo_de_la_semana_cuando_hay_tramos_cerca_entonces_el_mas_concurrido(session, client, yo):
    tranquilo = segment_at(session, yo, BEFORE, east_m=2000, name="Calle tranquila")
    popular = segment_at(session, yo, BEFORE - timedelta(hours=2), name="Recta del río")
    lejos = segment_at(session, yo, BEFORE - timedelta(hours=4), east_m=60_000, name="Lejos")
    for i in range(3):
        p = make_user(session, f"p{i}", segments_public=True)
        segments.match_activity(session, run(session, p, [0, 3000], start=BEFORE - timedelta(days=1)), [popular])
    assert segment_week._pick(session, yo.id, MONDAY).id == popular.id
    picked = segment_week.week_segment(session, yo.id)
    assert picked.id in (popular.id, tranquilo.id) and picked.id != lejos.id
    # No repite el de la semana pasada si hay otro cerca.
    previous = segment_week._pick(session, yo.id, MONDAY - timedelta(days=7))
    if previous is not None:
        assert picked.id != previous.id
    card = client.get("/api/v1/segments/week", headers=auth(yo)).json()
    assert card["segment"]["id"] == picked.id and card["week_total"] == 0 and card["my_best_s"] is not None


def test_tramo_de_la_semana_cuando_no_entrena_con_gps_entonces_null(session, client, yo):
    assert client.get("/api/v1/segments/week", headers=auth(yo)).json() is None


def test_cierre_de_semana_cuando_lo_ha_recorrido_entonces_resumen_con_puesto(session, yo, pushes):  # noqa: F811
    seg = segment_at(session, yo, BEFORE)
    segments.match_activity(session, run(session, yo, [0, 3000], start=this_week()),
                            [seg])  # fmt: skip
    pushes.clear()
    assert segment_week.close_week(session) == 1
    assert pushes[0]["user_id"] == yo.id and "1º de 1" in pushes[0]["body"]
    assert segment_week.close_week(session) == 1  # se reintenta sin duplicar el aviso
    assert len(pushes) == 1


def test_periodos_cuando_es_lunes_de_madrugada_entonces_empiezan_a_medianoche_de_madrid():
    # Domingo 23:30 UTC = lunes 00:30 en Madrid: la semana ya es la nueva.
    now = datetime(2026, 12, 6, 23, 30, tzinfo=UTC)
    assert segments._since("week", now) == datetime(2026, 12, 6, 23, 0, tzinfo=UTC)
    first = datetime(2026, 11, 30, 23, tzinfo=UTC)  # 1 de diciembre a medianoche en Madrid
    assert segments._since("month", first + timedelta(minutes=30)) == first
    new_year = datetime(2026, 12, 31, 23, tzinfo=UTC)
    assert segments._since("year", new_year + timedelta(minutes=30)) == new_year
    assert segments._since("all", now) is None
    assert segment_week._week_start(date(2026, 12, 7)) == datetime(2026, 12, 6, 23, 0, tzinfo=UTC)


# ─── Logros ──────────────────────────────────────────────────────────────────


def test_logros_cuando_pasa_por_tramos_entonces_primer_tramo_y_leyenda(session, yo):
    seg = segment_at(session, yo, at(30))
    for h in (20, 10):
        segments.match_activity(session, run(session, yo, [0, 3000], start=at(h)), [seg])
    keys = {c["key"] for c in segment_week.achievement_candidates(session, yo.id)}
    assert keys == {"seg_first", "seg_legend"}
    achievements.evaluate(session, yo.id, notify=False)
    saved = session.exec(select(Achievement).where(Achievement.user_id == yo.id, Achievement.kind == "segment")).all()
    assert {a.key for a in saved} == {"seg_first", "seg_legend"}


def test_logros_cuando_diez_mejoras_entonces_10_records(session, yo):
    seg = segment_at(session, yo, at(100), name="Pista")
    for k in range(10):
        segments.match_activity(session, run(session, yo, [0, 3000], speed=4.0 + 0.1 * (k + 1), start=at(90 - k)),
                                [seg])  # fmt: skip
    keys = {c["key"] for c in segment_week.achievement_candidates(session, yo.id)}
    assert "seg_pr_10" in keys
