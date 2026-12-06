"""Entrenador IA fase 3: barreras de seguridad, propuestas de sesiones nuevas en lote, borrados y su aceptación."""

import json
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlmodel import Session, select

from app.core.security import create_token
from app.models import Activity, CoachLog, PlannedBlock, PlannedSession, PlanProposal, User
from app.services import ai_tools, coach
from app.services import plan_guard as guard

TODAY = date.today()
MONDAY = TODAY - timedelta(days=TODAY.weekday())


def auth(user: User) -> dict:
    return {"Authorization": f"Bearer {create_token(user.id, 'access')}"}


def _item(day: date, kind: str = "easy", km: float = 8, **kw) -> guard.Item:
    return guard.Item(day=day, sport="running", kind=kind, km=km, stress=guard.KIND_STRESS[kind], **kw)


# ─── Barreras (funciones puras) ──────────────────────────────────────────────


def test_barreras_cuando_semana_sube_mas_del_15_entonces_aviso():
    new = [_item(MONDAY + timedelta(days=d), new=True) for d in (0, 2, 4)]
    warnings = guard.check(new, [], guard.Context(baseline_km_week=18, today=MONDAY))
    assert any("Máximo +15 %" in w for w in warnings)
    assert guard.check(new, [], guard.Context(baseline_km_week=22, today=MONDAY)) == []


def test_barreras_cuando_dos_duras_seguidas_o_tres_de_calidad_entonces_avisos():
    existing = [_item(MONDAY, "intervals", 10), _item(MONDAY + timedelta(days=3), "threshold", 10)]
    new = [_item(MONDAY + timedelta(days=1), "threshold", 10, new=True)]
    warnings = guard.check(new, existing, guard.Context(today=MONDAY))
    assert any("Dos días duros seguidos" in w for w in warnings)
    assert any("3 sesiones de calidad" in w for w in warnings)


def test_barreras_cuando_tirada_larga_mas_del_35_entonces_aviso():
    new = [_item(MONDAY + timedelta(days=6), "long", 16, new=True)]
    existing = [_item(MONDAY + timedelta(days=d), km=4) for d in (1, 3)]
    assert any("tirada larga" in w for w in guard.check(new, existing, guard.Context(today=MONDAY)))
    already = [_item(MONDAY + timedelta(days=6), "long", 16)]  # ya aceptada: añadir rodajes no avisa
    assert not guard.check([_item(MONDAY + timedelta(days=1), km=4, new=True)], already, guard.Context(today=MONDAY))


def test_barreras_cuando_rojo_acwr_dia_libre_o_lesion_entonces_avisos():
    hard = _item(MONDAY, "intervals", 10, new=True, avoid=("aquiles",), title="Cuestas cortas")
    ctx = guard.Context(acwr=1.45, red_light=True, weekdays=frozenset({1, 3}), injuries=frozenset({"aquiles"}),
                        today=MONDAY)  # fmt: skip
    text = " ".join(guard.check([hard], [], ctx))
    assert "semáforo" in text and "ACWR" in text and "lunes" in text and "lesión (aquiles)" in text


# ─── Propuestas en lote ──────────────────────────────────────────────────────


def _future(days: int) -> str:
    return (TODAY + timedelta(days=days)).isoformat()


def test_proponer_sesiones_cuando_clave_entonces_lote_con_bloques_y_sin_crear_nada(session: Session, user: User):
    batch, rows, warnings = coach.propose_sessions(
        session, user.id, [{"dia": _future(2), "clave": "umbral_crucero:0", "km": 10},
                           {"dia": _future(4), "clave": "fuerza_resistencia"}], "Toca umbral y fuerza")  # fmt: skip
    assert warnings == [] and len(rows) == 2 and all(r.batch_id == batch and r.action == "create" for r in rows)
    run = rows[0].change
    assert run["template"] == "umbral_crucero:0" and run["blocks"][1]["target_metric"] == "pace"
    assert rows[1].change["sport"] == "strength_training" and "Sentadilla goblet" in rows[1].change["notes"]
    assert session.exec(select(PlannedSession)).first() is None


def test_proponer_cuando_no_cumple_entonces_avisos_y_con_asumir_se_guardan(session: Session, user: User):
    items = [{"dia": _future(1), "clave": "vo2_series:0"}, {"dia": _future(2), "clave": "umbral_continuo:0"}]
    with pytest.raises(coach.GuardWarnings) as exc:
        coach.propose_sessions(session, user.id, items, "Bloque duro")
    assert any("Dos días duros seguidos" in w for w in exc.value.warnings)
    _, rows, warnings = coach.propose_sessions(session, user.id, items, "Lo pide la persona", accept_warnings=True)
    assert warnings and rows[0].change["avisos"] == warnings


def test_proponer_cuando_datos_mal_entonces_error(session: Session, user: User):
    for items in (
        [{"dia": "ayer"}],
        [{"dia": _future(-1), "clave": "rodaje_aerobico"}],
        [{"dia": _future(1), "clave": "no_existe"}],
        [{"dia": _future(1), "deporte": "running"}],
        [],
    ):
        with pytest.raises(coach.CoachError):
            coach.propose_sessions(session, user.id, items, "motivo")
    with pytest.raises(coach.CoachError, match="motivo"):
        coach.propose_sessions(session, user.id, [{"dia": _future(1), "clave": "rodaje_aerobico"}], " ")


def test_aceptar_lote_cuando_crear_entonces_sesion_del_entrenador_y_diario(session: Session, user: User):
    batch, rows, _ = coach.propose_sessions(session, user.id, [{"dia": _future(3), "clave": "vo2_billat:0"}],
                                            "Falta VO2max")  # fmt: skip
    coach.decide_batch(session, user.id, batch, True)
    planned = session.exec(select(PlannedSession)).one()
    assert planned.source == "coach" and planned.template_key == "vo2_billat:0" and planned.session_kind == "intervals"
    assert len(session.exec(select(PlannedBlock).where(PlannedBlock.session_id == planned.id)).all()) == 3
    session.refresh(rows[0])
    assert rows[0].status == "accepted" and rows[0].planned_session_id == planned.id
    assert session.exec(select(CoachLog)).one().related_session_id == planned.id


def test_microciclo_cuando_sustituir_entonces_quita_lo_no_hecho_y_respeta_lo_hecho(session: Session, user: User):
    act = Activity(user_id=user.id, sport="running", start_time=datetime.now(UTC), duration_s=1800)
    session.add(act)
    session.commit()
    done = PlannedSession(user_id=user.id, day=TODAY, sport="running", title="Hecha", activity_id=act.id)
    old = PlannedSession(user_id=user.id, day=TODAY + timedelta(days=2), sport="running", title="Antigua")
    session.add_all([done, old])
    session.commit()
    _, text = ai_tools.execute(session, user.id, "proponer_microciclo", {
        "sesiones": [{"dia": _future(1), "clave": "rodaje_aerobico", "km": 6},
                     {"dia": _future(3), "clave": "larga_continua", "km": 8}],
        "motivo": "Semana de descarga", "asumir_avisos": True,
    })  # fmt: skip
    effect = json.loads(text)["efecto"]
    assert effect["tipo"] == "propuesta_lote" and "quitar 1" in effect["resumen"]
    coach.decide_batch(session, user.id, effect["lote"], True)
    titles = {p.title for p in session.exec(select(PlannedSession)).all()}
    assert titles == {"Hecha", "Rodaje aeróbico", "Tirada larga"}
    deleted = session.exec(select(PlanProposal).where(PlanProposal.action == "delete")).one()
    assert deleted.status == "accepted" and deleted.planned_session_id is None and deleted.change["title"] == "Antigua"


def test_borrar_cuando_sesion_hecha_o_ajena_entonces_error(session: Session, user: User):
    act = Activity(user_id=user.id, sport="running", start_time=datetime.now(UTC), duration_s=1800)
    session.add(act)
    session.commit()
    done = PlannedSession(user_id=user.id, day=TODAY, sport="running", title="Hecha", activity_id=act.id)
    session.add(done)
    session.commit()
    with pytest.raises(coach.CoachError, match="no estén hechas"):
        coach.propose_delete(session, user.id, {"sesion_id": done.id, "motivo": "x"})
    with pytest.raises(coach.CoachError, match="No existe"):
        coach.propose_delete(session, user.id, {"sesion_id": 999_999, "motivo": "x"})


def test_herramienta_cuando_avisos_entonces_no_propone_nada(session: Session, user: User):
    _, text = ai_tools.execute(session, user.id, "proponer_sesiones", {
        "sesiones": [{"dia": _future(1), "clave": "vo2_series:0"}, {"dia": _future(2), "clave": "vo2_minutos:0"}],
        "motivo": "Más intensidad",
    })  # fmt: skip
    data = json.loads(text)
    assert data["ok"] is False and data["avisos"]
    assert session.exec(select(PlanProposal)).first() is None


# ─── API ─────────────────────────────────────────────────────────────────────


def test_api_cuando_lote_entonces_lista_con_accion_y_aceptar_todo(client, session: Session, user: User):
    batch, _, _ = coach.propose_sessions(session, user.id, [{"dia": _future(2), "clave": "rodaje_rectas:0"},
                                                            {"dia": _future(5), "clave": "core_corredor"}],
                                         "Variedad")  # fmt: skip
    h = auth(user)
    pending = client.get("/api/v1/coach/proposals", headers=h).json()
    assert {p["action"] for p in pending} == {"create"} and {p["batch_id"] for p in pending} == {batch}
    assert pending[0]["planned_session_id"] is None and pending[0]["session_title"]
    res = client.post(f"/api/v1/coach/proposals/batch/{batch}/accept", headers=h)
    assert res.status_code == 200 and all(p["status"] == "accepted" for p in res.json())
    sessions = client.get("/api/v1/plans", headers=h, params={"date_from": _future(0), "date_to": _future(7)}).json()
    assert {s["source"] for s in sessions} == {"coach"}
    assert client.post(f"/api/v1/coach/proposals/batch/{batch}/accept", headers=h).status_code == 404
