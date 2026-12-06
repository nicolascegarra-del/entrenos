"""Entrenador IA, fase 4: chequeo de la mañana, recalibrado de zonas y análisis tras cada sesión."""

import json
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlmodel import Session, select

from app.core.crypto import encrypt_secret
from app.core.security import create_token
from app.models import (
    Activity,
    ActivityReview,
    AiProvider,
    AiProviderConfig,
    AiReviewSettings,
    AthleteZones,
    CoachLog,
    PlannedBlock,
    PlannedSession,
    PlanProposal,
    User,
)
from app.services import activity_review, coach, coach_briefing, coach_log
from app.services import morning_check as mc
from app.services.llm import Chunk, LLMError


def auth(user: User) -> dict:
    return {"Authorization": f"Bearer {create_token(user.id, 'access')}"}


def _ai(session: Session, user: User) -> None:
    session.add(AiProviderConfig(user_id=user.id, provider=AiProvider.ANTHROPIC, model="claude-sonnet-5-5",
                                 key_enc=encrypt_secret("sk-test-1234"), key_last4="1234", enabled=True,
                                 is_default=True))  # fmt: skip
    session.commit()


def _auto(session: Session, user: User) -> None:
    session.add(AiReviewSettings(user_id=user.id, enabled=True))
    session.commit()


def _today(session: Session, user: User) -> date:
    return mc.local_now(session, user.id).date()


def _session(session: Session, user: User, day: date, title: str = "Series 6×1000", kind: str | None = "intervals",
             sport: str = "running") -> PlannedSession:  # fmt: skip
    s = PlannedSession(user_id=user.id, day=day, sport=sport, title=title, session_kind=kind)
    session.add(s)
    session.commit()
    session.refresh(s)
    session.add(PlannedBlock(session_id=s.id, position=0, kind="interval", repeat=6, distance_m=1000,
                             recovery_duration_s=90))  # fmt: skip
    session.commit()
    return s


@pytest.fixture
def ready(session, user):
    """Persona con IA y análisis automático activados."""
    _ai(session, user)
    _auto(session, user)
    return user


@pytest.fixture
def amber(monkeypatch):
    """Semáforo ámbar con sus motivos (el resto del diagnóstico, real)."""
    monkeypatch.setattr(coach_briefing, "light",
                        lambda *a, **k: ("ámbar", ["HRV 41 ms, un 18 % bajo tu media", "5 h 40 de sueño"]))  # fmt: skip


@pytest.fixture
def llm(monkeypatch):
    """Modelo simulado: devuelve `llm.reply` y guarda lo que se le pidió."""

    class Fake:
        reply = ""
        calls: list[dict] = []

        def __call__(self, provider, api_key, model, system, messages, client=None, tools=None, executor=None,
                     task="auto"):  # fmt: skip
            self.calls.append({"model": model, "system": system, "task": task, "tools": tools})
            yield Chunk(text=self.reply)
            yield Chunk(input_tokens=500, output_tokens=60)

    fake = Fake()
    fake.calls = []
    monkeypatch.setattr(mc, "stream_chat", fake)
    return fake


CHANGE = {
    "decision": "cambiar",
    "mensaje": "Tu HRV está un 18 % por debajo de lo normal y has dormido 5 h 40. Te propongo cambiar las series "
    "por 45' suaves.",
    "nuevo_titulo": "Rodaje suave 45'",
    "notas": "45' en Z1-Z2 (FC < 145). Si te notas peor, 30'.",
    "bloques": [{"kind": "steady", "duration_s": 2700}],
}


# ─── Cuándo se hace ──────────────────────────────────────────────────────────


def test_chequeo_cuando_sin_cuenta_de_ia_entonces_no_hace_nada(session, user, amber, llm):
    _auto(session, user)
    _session(session, user, _today(session, user))
    out = mc.run(session, user.id)
    assert out.status == "omitido" and llm.calls == []
    assert session.exec(select(CoachLog)).all() == []


def test_chequeo_cuando_analisis_automatico_desactivado_entonces_no_hace_nada(session, user, amber, llm):
    _ai(session, user)
    _session(session, user, _today(session, user))
    assert mc.run(session, user.id).status == "omitido" and llm.calls == []


def test_chequeo_cuando_semaforo_verde_entonces_no_llama_al_modelo(session, ready, monkeypatch, llm):
    monkeypatch.setattr(coach_briefing, "light", lambda *a, **k: ("verde", []))
    _session(session, ready, _today(session, ready))
    out = mc.run(session, ready.id)
    assert out.status == "omitido" and "verde" in out.detail and llm.calls == []


def test_chequeo_cuando_sin_sesion_hoy_entonces_no_llama_al_modelo(session, ready, amber, llm):
    _session(session, ready, _today(session, ready) + timedelta(days=1))
    out = mc.run(session, ready.id)
    assert out.detail == "sin sesión hoy" and llm.calls == []


# ─── Decisiones con el modelo simulado ───────────────────────────────────────


def test_chequeo_cuando_cambiar_entonces_crea_propuesta_y_anota_en_el_diario(session, ready, amber, llm):
    planned = _session(session, ready, _today(session, ready))
    llm.reply = "```json\n" + json.dumps(CHANGE, ensure_ascii=False) + "\n```"
    out = mc.run(session, ready.id)
    assert out.status == "hecho" and out.decision == "cambiar" and out.proposal_id
    call = llm.calls[0]
    assert call["model"] == "claude-haiku-5-5" and call["task"] == "auto" and call["tools"] is None
    assert "MODO CHEQUEO DEL DÍA" in call["system"] and "SEMÁFORO ÁMBAR" in call["system"]
    assert "Series 6×1000" in call["system"] and "DIARIO DEL ENTRENADOR" in call["system"]
    proposal = session.get(PlanProposal, out.proposal_id)
    assert proposal.planned_session_id == planned.id and proposal.status == "pending"
    assert proposal.change["title"] == "Rodaje suave 45'" and proposal.change["blocks"][0]["duration_s"] == 2700
    assert "18 %" in proposal.reason
    log = session.exec(select(CoachLog)).one()
    assert log.kind == "aviso" and log.summary.startswith("Chequeo de la mañana · cambiar: Tu HRV")
    assert log.related_session_id == planned.id


def test_chequeo_cuando_ya_hecho_hoy_entonces_uno_al_dia(session, ready, amber, llm):
    _session(session, ready, _today(session, ready))
    llm.reply = json.dumps(CHANGE)
    assert mc.run(session, ready.id).status == "hecho"
    again = mc.run(session, ready.id)
    assert again.status == "omitido" and again.detail == "ya hecho hoy" and len(llm.calls) == 1
    assert len(session.exec(select(PlanProposal)).all()) == 1


def test_chequeo_cuando_mantener_entonces_anota_sin_propuesta(session, ready, amber, llm):
    _session(session, ready, _today(session, ready))
    llm.reply = json.dumps({"decision": "mantener", "mensaje": "HRV un 9 % baja pero frescura +4: mantén las series."})
    out = mc.run(session, ready.id)
    assert out.decision == "mantener" and out.proposal_id is None
    assert session.exec(select(PlanProposal)).all() == []
    view = mc.today_view(session, ready.id)
    assert view["decision"] == "mantener" and "frescura +4" in view["message"] and view["proposal"] is None


@pytest.mark.parametrize(
    "reply",
    [
        "Hoy mejor suave.",  # sin JSON
        '{"decision": "entrenar a tope", "mensaje": "Vamos a por todas hoy mismo."}',  # decisión desconocida
        '{"decision": "cambiar", "mensaje": "Cambia la sesión por algo más suave."}',  # cambia sin decir qué
        '{"decision": "suavizar", "mensaje": "Recorta", "bloques": [{"kind": "volar"}]}',  # bloques no válidos
    ],
)
def test_chequeo_cuando_respuesta_no_valida_entonces_no_hace_nada(session, ready, amber, llm, reply):
    _session(session, ready, _today(session, ready))
    llm.reply = reply
    out = mc.run(session, ready.id)
    assert out.status == "omitido" and session.exec(select(PlanProposal)).all() == []
    assert session.exec(select(CoachLog)).all() == []


def test_chequeo_cuando_error_del_proveedor_entonces_no_hace_nada(session, ready, amber, monkeypatch):
    def failing(*args, **kwargs):
        raise LLMError("Sin saldo.", 429)
        yield  # pragma: no cover

    monkeypatch.setattr(mc, "stream_chat", failing)
    _session(session, ready, _today(session, ready))
    assert mc.run(session, ready.id).status == "omitido"
    assert session.exec(select(CoachLog)).all() == []


def test_chequeo_cuando_descansar_entonces_al_aceptar_queda_sin_bloques(session, ready, amber, llm):
    planned = _session(session, ready, _today(session, ready))
    llm.reply = json.dumps({"decision": "descansar", "mensaje": "Semáforo rojo: 4 h 50 de sueño y FC en reposo +7."})
    out = mc.run(session, ready.id)
    proposal = session.get(PlanProposal, out.proposal_id)
    assert proposal.change["title"] == "Descanso" and proposal.change["blocks"] == []
    coach.decide(session, ready.id, proposal.id, True)
    session.refresh(planned)
    assert planned.title == "Descanso"
    assert session.exec(select(PlannedBlock).where(PlannedBlock.session_id == planned.id)).all() == []


# ─── API y acciones ──────────────────────────────────────────────────────────


def test_api_chequeo_cuando_no_hay_entonces_vacio(client, session, ready):
    r = client.get("/api/v1/coach/morning-check", headers=auth(ready))
    assert r.status_code == 200
    body = r.json()
    assert body["decision"] is None and body["proposal"] is None and body["test_proposal"] is None
    assert client.post("/api/v1/coach/morning-check/accept", headers=auth(ready)).status_code == 404


def test_api_chequeo_cuando_aceptar_entonces_aplica_la_propuesta(client, session, ready, amber, llm):
    planned = _session(session, ready, _today(session, ready))
    llm.reply = json.dumps(CHANGE)
    mc.run(session, ready.id)
    body = client.get("/api/v1/coach/morning-check", headers=auth(ready)).json()
    assert body["decision"] == "cambiar" and body["message"].startswith("Tu HRV")
    assert body["proposal"]["status"] == "pending" and body["proposal"]["session_title"] == "Series 6×1000"
    r = client.post("/api/v1/coach/morning-check/accept", headers=auth(ready))
    assert r.status_code == 200 and r.json()["proposal"]["status"] == "accepted"
    session.refresh(planned)
    assert planned.title == "Rodaje suave 45'"


def test_api_chequeo_cuando_mantener_entonces_rechaza_y_no_cambia(client, session, ready, amber, llm):
    planned = _session(session, ready, _today(session, ready))
    llm.reply = json.dumps(CHANGE)
    mc.run(session, ready.id)
    r = client.post("/api/v1/coach/morning-check/keep", headers=auth(ready))
    assert r.status_code == 200 and r.json()["proposal"]["status"] == "rejected"
    session.refresh(planned)
    assert planned.title == "Series 6×1000"
    assert client.post("/api/v1/coach/morning-check/keep", headers=auth(ready)).status_code == 404
    assert client.post("/api/v1/coach/morning-check/otra", headers=auth(ready)).status_code == 404


# ─── Disparadores ────────────────────────────────────────────────────────────


def test_tras_sincronizar_cuando_madrugada_o_ya_hecho_entonces_no_toca(session, ready):
    night = datetime(2026, 12, 6, 3, 0, tzinfo=UTC)  # 4:00 en Madrid
    morning = datetime(2026, 12, 6, 7, 0, tzinfo=UTC)
    assert not mc.due_after_sync(session, ready.id, night)
    assert mc.due_after_sync(session, ready.id, morning)
    coach_log.add(session, ready.id, "aviso", "Chequeo de la mañana · mantener: todo bien hoy.", day=date(2026, 12, 6))
    assert not mc.due_after_sync(session, ready.id, morning)


def test_respaldo_de_las_9_cuando_toca_entonces_solo_quien_tiene_ia_y_analisis(session, ready):
    other = User(email="otra@example.com", password_hash="x")
    session.add(other)
    session.commit()
    _ai(session, other)  # con IA pero sin análisis automático
    assert mc.due_users(session, datetime(2026, 12, 6, 7, 0, tzinfo=UTC)) == []  # 8:00 en Madrid
    assert mc.due_users(session, datetime(2026, 12, 6, 9, 0, tzinfo=UTC)) == [ready.id]


def test_tras_sincronizar_cuando_toca_entonces_encola(session, ready, monkeypatch):
    from app.tasks import coach as coach_tasks

    sent = []
    monkeypatch.setattr(mc, "due_after_sync", lambda *a, **k: True)
    monkeypatch.setattr(coach_tasks.morning_check_task, "apply_async", lambda args, argsrepr=None: sent.append(args))
    assert mc.enqueue_after_sync(session, ready.id) and sent == [[ready.id]]


# ─── Recalibrado de zonas ────────────────────────────────────────────────────


def _zones(session: Session, user: User, age_days: int) -> None:
    since = _today(session, user) - timedelta(days=age_days)
    session.add(AthleteZones(user_id=user.id, sport="running", valid_from=since, thresholds={"lthr": 170}, zones={}))
    session.commit()


def test_recalibrado_cuando_zonas_viejas_entonces_propone_test_en_rodaje_suave(session, ready, monkeypatch, llm):
    monkeypatch.setattr(coach_briefing, "light", lambda *a, **k: ("verde", []))
    today = _today(session, ready)
    _zones(session, ready, 70)
    _session(session, ready, today + timedelta(days=1), "Series", "intervals")
    easy_next_to_hard = _session(session, ready, today + timedelta(days=2), "Rodaje", "easy")
    easy = _session(session, ready, today + timedelta(days=4), "Rodaje suave", "easy")
    mc.run(session, ready.id)
    proposal = session.exec(select(PlanProposal)).one()
    assert proposal.planned_session_id == easy.id != easy_next_to_hard.id
    assert proposal.change["test_protocol"] == "run_30min" and proposal.change["title"].startswith("Test:")
    assert "10 semanas" in proposal.reason and proposal.status == "pending"  # propuesta, nunca aplicada
    session.refresh(easy)
    assert easy.test_protocol is None and llm.calls == []
    assert mc.today_view(session, ready.id)["test_proposal"].id == proposal.id
    # Al aceptarla, la sesión pasa a ser de test (se analizará sola al sincronizar).
    coach.decide(session, ready.id, proposal.id, True)
    session.refresh(easy)
    assert easy.test_protocol == "run_30min" and easy.session_kind == "test"


def test_recalibrado_cuando_zonas_recientes_o_ya_propuesto_entonces_nada(session, ready):
    today = _today(session, ready)
    _session(session, ready, today + timedelta(days=3), "Rodaje", "easy")
    _zones(session, ready, 30)
    assert mc.maybe_recalibrate(session, ready.id, today) is None
    session.exec(select(AthleteZones)).one().valid_from = today - timedelta(days=70)
    session.commit()
    assert mc.maybe_recalibrate(session, ready.id, today) is not None
    assert mc.maybe_recalibrate(session, ready.id, today) is None  # ya hay una pendiente
    assert len(session.exec(select(PlanProposal)).all()) == 1


def test_recalibrado_cuando_no_hay_hueco_entonces_solo_aviso(session, ready):
    today = _today(session, ready)
    _zones(session, ready, 90)
    assert mc.maybe_recalibrate(session, ready.id, today) is None
    log = session.exec(select(CoachLog)).one()
    assert log.kind == "aviso" and log.summary.startswith("Recalibrado") and "12 semanas" in log.summary
    assert mc.maybe_recalibrate(session, ready.id, today) is None
    assert len(session.exec(select(CoachLog)).all()) == 1  # no se repite cada mañana


# ─── Análisis tras cada sesión ───────────────────────────────────────────────


def test_analisis_cuando_genera_entonces_incluye_diagnostico_diario_y_plan(session, ready, monkeypatch):
    a = Activity(user_id=ready.id, sport="running", name="Series", duration_s=3000, distance_m=10000,
                 start_time=datetime.now(UTC) - timedelta(hours=2), avg_hr=160)  # fmt: skip
    session.add(a)
    session.commit()
    session.refresh(a)
    planned = PlannedSession(user_id=ready.id, day=a.start_time.date(), sport="running", title="Series 6×1000",
                             session_kind="intervals", activity_id=a.id, compliance_score=82)  # fmt: skip
    session.add(planned)
    review = ActivityReview(activity_id=a.id, user_id=ready.id)
    session.add(review)
    session.commit()
    coach_log.add(session, ready.id, "prescripcion", "Series a 4:05, no más rápido")
    seen = {}

    def fake(provider, api_key, model, system, messages, tools=None, executor=None, client=None):
        seen.update(system=system, question=messages[0]["content"])
        yield Chunk(text="**Cómo ha ido**: 6×1000 a 4:02, un pelín rápidas.\n**Efecto en tu semana**: mantén.")

    monkeypatch.setattr(activity_review, "stream_chat", fake)
    monkeypatch.setattr(activity_review.notifications, "notify", lambda *a, **k: True)
    out = activity_review.generate(session, review.id)
    assert out.status == "done"
    assert "**Lecciones**" in seen["system"] and "**Efecto en tu semana**" in seen["system"]
    q = seen["question"]
    assert "DIAGNÓSTICO DEL ENTRENADOR" in q and "DIARIO DEL ENTRENADOR" in q and "Series a 4:05" in q
    assert "SESIÓN PLANIFICADA: «Series 6×1000»" in q and "cumplimiento 82 %" in q
