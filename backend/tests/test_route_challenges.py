"""Retos con recorrido: crear desde actividad, ruta o tramo, aceptar, resolverse al sincronizar, plazo y fantasma."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlmodel import select

from app.models import PlannedRoute, RouteChallenge
from app.services import modules, route_challenges, segments
from app.services.social import today_local
from tests.social_fixtures import auth, befriend, make_user, pushes  # noqa: F401
from tests.test_segments import DEG, _sin_cola, make_segment, run  # noqa: F401

API = "/api/v1/social/challenges"


def later(minutes: int = 5) -> datetime:
    """Inicio de una actividad posterior a la aceptación del reto."""
    return datetime.now(UTC) + timedelta(minutes=minutes)


@pytest.fixture
def pareja(session):
    """Yo y Ana, que nos seguimos mutuamente."""
    yo = make_user(session, "yo_mismo", "Yo")
    ana = make_user(session, "ana", "Ana")
    befriend(session, yo, ana)
    befriend(session, ana, yo)
    return yo, ana


def reto_desde_actividad(client, yo, ana, session, days: int = 7) -> dict:
    mia = run(session, yo, [0, 3000])  # 4 m/s
    res = client.post(
        API, json={"opponent_id": ana.id, "source": "activity", "source_id": mia.id, "days": days}, headers=auth(yo)
    )
    assert res.status_code == 201, res.text
    return res.json()


def test_crear_desde_actividad_cuando_amigos_entonces_tiempo_a_batir_sin_extremos_y_aviso(
    session,
    client,
    pareja,
    pushes,  # noqa: F811
):
    yo, ana = pareja
    ch = reto_desde_actividad(client, yo, ana, session)
    assert ch["mode"] == "beat_time" and ch["status"] == "pending" and ch["role"] == "challenger"
    assert ch["distance_m"] == pytest.approx(2400, abs=15)  # 3000 m menos 300 m por cada extremo
    assert ch["target_s"] == pytest.approx(600, abs=5)
    # El recorrido no enseña los 300 m del principio (donde vive).
    assert ch["geometry"][0][0] >= 40 + 290 * DEG
    assert [p["user_id"] for p in pushes] == [ana.id]
    assert pushes[0]["url"] == f"/social/retos/{ch['id']}"
    # La otra persona lo ve como recibido.
    lists = client.get(API, headers=auth(ana)).json()
    assert [c["id"] for c in lists["incoming"]] == [ch["id"]] and lists["incoming"][0]["role"] == "opponent"


def test_crear_cuando_no_nos_seguimos_entonces_403(session, client):
    yo = make_user(session, "yo_mismo", "Yo")
    otro = make_user(session, "otro", "Otro")
    mia = run(session, yo, [0, 3000])
    res = client.post(API, json={"opponent_id": otro.id, "source": "activity", "source_id": mia.id}, headers=auth(yo))
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "NOT_FRIENDS"


def test_crear_cuando_actividad_ajena_o_corta_entonces_error(session, client, pareja):
    yo, ana = pareja
    suya = run(session, ana, [0, 3000])
    res = client.post(API, json={"opponent_id": ana.id, "source": "activity", "source_id": suya.id}, headers=auth(yo))
    assert res.status_code == 404
    corta = run(session, yo, [0, 900])  # 900 - 600 de zona oculta = 300 m
    res = client.post(API, json={"opponent_id": ana.id, "source": "activity", "source_id": corta.id}, headers=auth(yo))
    assert res.status_code == 400 and res.json()["error"]["code"] == "BAD_LENGTH"


def test_limite_cuando_tres_abiertos_con_la_misma_persona_entonces_409(session, client, pareja):
    yo, ana = pareja
    for _ in range(3):
        reto_desde_actividad(client, yo, ana, session)
    mia = run(session, yo, [0, 3000])
    res = client.post(API, json={"opponent_id": ana.id, "source": "activity", "source_id": mia.id}, headers=auth(yo))
    assert res.status_code == 409 and res.json()["error"]["code"] == "CHALLENGE_LIMIT"


def test_estados_cuando_acciones_de_quien_no_toca_entonces_409(session, client, pareja):
    yo, ana = pareja
    ch = reto_desde_actividad(client, yo, ana, session)
    assert client.post(f"{API}/{ch['id']}/accept", headers=auth(yo)).status_code == 409  # el retador no acepta
    assert client.post(f"{API}/{ch['id']}/cancel", headers=auth(ana)).status_code == 409  # la retada no cancela
    assert client.post(f"{API}/{ch['id']}/decline", headers=auth(ana)).json()["status"] == "declined"
    assert client.post(f"{API}/{ch['id']}/accept", headers=auth(ana)).status_code == 409  # ya no está pendiente
    extrano = make_user(session, "extrano", "Extraño")
    assert client.get(f"{API}/{ch['id']}", headers=auth(extrano)).status_code == 404


def test_resolver_cuando_la_retada_bate_el_tiempo_entonces_gana_al_momento_y_hay_fantasma(
    session,
    client,
    pareja,
    pushes,  # noqa: F811
):
    yo, ana = pareja
    ch = reto_desde_actividad(client, yo, ana, session)
    client.post(f"{API}/{ch['id']}/accept", headers=auth(ana))
    # Una actividad anterior a aceptar no cuenta.
    vieja = run(session, ana, [0, 3000], speed=6, start=datetime.now(UTC) - timedelta(hours=2))
    assert route_challenges.match_activity(session, vieja) == 0
    pushes.clear()
    rapida = run(session, ana, [0, 3000], speed=5, start=later())
    assert route_challenges.match_activity(session, rapida) == 1
    data = client.get(f"{API}/{ch['id']}", headers=auth(yo)).json()
    assert data["status"] == "finished" and data["winner"] == "other"
    assert data["their_best_s"] == pytest.approx(480, abs=5) and data["can_rematch"] is True
    assert {p["user_id"] for p in pushes} == {yo.id, ana.id}
    assert any("batido" in p["title"] for p in pushes)

    ghost = client.get(f"{API}/{ch['id']}/ghost", headers=auth(ana)).json()
    assert ghost["available"] is True
    assert ghost["points"][-1]["gap_s"] == pytest.approx(-120, abs=6)  # Ana, 2 min por delante al final
    assert len(ghost["splits"]) == 2
    assert ghost["splits"][0]["challenger"] == pytest.approx(250, abs=3)
    assert ghost["splits"][0]["diff"] == pytest.approx(-50, abs=3)


def test_resolver_cuando_mas_lenta_y_vence_el_plazo_entonces_gana_el_retador(session, client, pareja):
    yo, ana = pareja
    ch = reto_desde_actividad(client, yo, ana, session, days=3)
    client.post(f"{API}/{ch['id']}/accept", headers=auth(ana))
    lenta = run(session, ana, [0, 3000], speed=3, start=later())
    assert route_challenges.match_activity(session, lenta) == 1  # mejora su propia marca, pero no gana
    assert client.get(f"{API}/{ch['id']}", headers=auth(yo)).json()["status"] == "active"
    assert route_challenges.close_expired(session, today_local() + timedelta(days=4)) == 1
    data = client.get(f"{API}/{ch['id']}", headers=auth(yo)).json()
    assert data["status"] == "finished" and data["winner"] == "me"


def test_resolver_cuando_otro_recorrido_entonces_no_cuenta(session, client, pareja):
    yo, ana = pareja
    ch = reto_desde_actividad(client, yo, ana, session)
    client.post(f"{API}/{ch['id']}/accept", headers=auth(ana))
    desvio = run(session, ana, [0, 3000], speed=6, start=later(), lon_shift=lambda d: 300 if 1000 < d < 2000 else 0)
    assert route_challenges.match_activity(session, desvio) == 0


def test_match_new_cuando_sincroniza_entonces_resuelve_los_retos(session, client, pareja):
    yo, ana = pareja
    ch = reto_desde_actividad(client, yo, ana, session)
    client.post(f"{API}/{ch['id']}/accept", headers=auth(ana))
    before = datetime.now(UTC)
    run(session, ana, [0, 3000], speed=5, start=later())
    segments.match_new(session, ana.id, before)
    assert session.get(RouteChallenge, ch["id"]).status == "finished"


def test_tramo_sin_pasada_propia_cuando_vence_entonces_gana_el_mas_rapido(session, client, pareja):
    yo, ana = pareja
    seg = make_segment(session, ana)  # el tramo es de Ana; yo nunca lo he recorrido
    res = client.post(API, json={"opponent_id": ana.id, "source": "segment", "source_id": seg.id}, headers=auth(yo))
    ch = res.json()
    assert ch["mode"] == "fastest" and ch["target_s"] is None
    client.post(f"{API}/{ch['id']}/accept", headers=auth(ana))
    route_challenges.match_activity(session, run(session, yo, [0, 3000], speed=5, start=later()))
    route_challenges.match_activity(session, run(session, ana, [0, 3000], speed=4, start=later(10)))
    data = client.get(f"{API}/{ch['id']}", headers=auth(yo)).json()
    assert data["status"] == "active" and data["my_best_s"] == pytest.approx(200, abs=3)
    route_challenges.close_expired(session, today_local() + timedelta(days=8))
    assert client.get(f"{API}/{ch['id']}", headers=auth(yo)).json()["winner"] == "me"


def test_ruta_planificada_cuando_reto_entonces_modo_el_mas_rapido(session, client, pareja):
    yo, ana = pareja
    geometry = [[40 + d * DEG, -3.0, 600.0] for d in range(0, 2010, 10)]
    route = PlannedRoute(user_id=yo.id, name="Vuelta al parque", mode="asfalto", waypoints=[], geometry=geometry,
                         profile=[], surfaces=[], waytypes=[], distance_m=2000, ascent_m=0, descent_m=0)  # fmt: skip
    session.add(route)
    session.commit()
    res = client.post(API, json={"opponent_id": ana.id, "source": "route", "source_id": route.id}, headers=auth(yo))
    assert res.status_code == 201
    ch = res.json()
    assert ch["mode"] == "fastest" and ch["distance_m"] == pytest.approx(2000, abs=10)


def test_gpx_guardar_ruta_y_revancha(session, client, pareja):
    yo, ana = pareja
    ch = reto_desde_actividad(client, yo, ana, session)
    gpx = client.get(f"{API}/{ch['id']}/gpx", headers=auth(ana))
    assert gpx.status_code == 200 and b"<trkpt" in gpx.content
    saved = client.post(f"{API}/{ch['id']}/save-route", headers=auth(ana))
    assert saved.status_code == 201
    route = session.get(PlannedRoute, saved.json()["route_id"])
    assert route.user_id == ana.id and route.name.startswith("Reto:")
    # La revancha solo llega al terminar.
    assert client.post(f"{API}/{ch['id']}/rematch", headers=auth(ana)).status_code == 409
    client.post(f"{API}/{ch['id']}/accept", headers=auth(ana))
    route_challenges.match_activity(session, run(session, ana, [0, 3000], speed=5, start=later()))
    res = client.post(f"{API}/{ch['id']}/rematch", json={"days": 5}, headers=auth(yo))
    assert res.status_code == 201
    new = res.json()
    # Yo perdí: mi revancha tiene como objetivo mi mejor tiempo y reta a Ana.
    assert new["role"] == "challenger" and new["other"]["user_id"] == ana.id
    assert new["target_s"] == pytest.approx(600, abs=5)
    assert len(session.exec(select(RouteChallenge)).all()) == 2


def test_pendiente_cuando_vence_el_plazo_entonces_caduca(session, client, pareja):
    yo, ana = pareja
    ch = reto_desde_actividad(client, yo, ana, session, days=1)
    route_challenges.close_expired(session, today_local() + timedelta(days=2))
    assert session.get(RouteChallenge, ch["id"]).status == "expired"


def test_retos_cuando_modulo_apagado_entonces_404(session, client, pareja):
    yo, _ = pareja
    modules.set_modules(session, {"social": False}, None)
    assert client.get(API, headers=auth(yo)).status_code == 404
