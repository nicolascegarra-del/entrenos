"""Entrenador IA, fase 1: prompt por módulos, modelo por tarea, razonamiento, diario y resumen de conversación."""

import json
from datetime import date, timedelta

import httpx
import pytest
from sqlmodel import Session, select

from app.core.crypto import encrypt_secret
from app.core.security import create_token
from app.models import (
    AiProvider,
    AiProviderConfig,
    ChatConversation,
    ChatMessage,
    CoachLog,
    PlannedSession,
    PlanProposal,
    User,
)
from app.services import ai_tools, coach, coach_log, coach_prompts, llm


def auth(user: User) -> dict:
    return {"Authorization": f"Bearer {create_token(user.id, 'access')}"}


def _config(session: Session, user: User, provider: str = "anthropic", model: str = "claude-sonnet-5-5",
            auto_model: str | None = None) -> AiProviderConfig:  # fmt: skip
    config = AiProviderConfig(user_id=user.id, provider=provider, key_enc=encrypt_secret("sk-test-1234"),
                              key_last4="1234", model=model, auto_model=auto_model, enabled=True,
                              is_default=True)  # fmt: skip
    session.add(config)
    session.commit()
    return config


# ─── Prompt por módulos ──────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("question", "mode"),
    [
        ("¿Qué hago hoy? He dormido mal", "chequeo"),
        ("Dame la estrategia para la media maratón", "carrera"),
        ("Planifica la semana que viene", "planificacion"),
        ("¿Qué tal el rodaje de ayer?", "analisis"),
        ("¿Qué es el umbral?", "charla"),
    ],
)
def test_detectar_modo_cuando_pregunta_entonces_modo(question, mode):
    assert coach_prompts.detect_mode(question) == mode


def test_detectar_modo_cuando_la_app_lo_fija_entonces_manda_la_app():
    assert coach_prompts.detect_mode("¿Qué tal el rodaje?", "planificacion") == "planificacion"
    assert coach_prompts.detect_mode("hola", "interview") == "charla"


def test_prompt_cuando_modo_entonces_base_modulo_ejemplos_y_contexto():
    text = coach_prompts.system_prompt("CONTEXTO X", "chequeo", "EXTRA Y")
    assert "CÓMO RAZONAS" in text and "MODO CHEQUEO DEL DÍA" in text and "EJEMPLOS" in text
    assert "MODO PLANIFICACIÓN" not in text
    assert text.index("CONTEXTO X") < text.index("EXTRA Y")
    assert "escucha a tu cuerpo" in text  # aparece solo como relleno prohibido
    assert "anotar_recomendacion" in text and "[[opciones:" in text


# ─── Modelo por tarea y razonamiento ─────────────────────────────────────────


def test_modelo_por_tarea_cuando_sin_auto_entonces_recomendado_barato():
    assert llm.model_for(AiProvider.ANTHROPIC, "claude-opus-5-5", None, "chat") == "claude-opus-5-5"
    assert llm.model_for(AiProvider.ANTHROPIC, "claude-opus-5-5", None, "auto") == "claude-haiku-5-5"
    assert llm.model_for(AiProvider.OPENAI, "gpt-5", "gpt-4.1-mini", "auto") == "gpt-4.1-mini"


def _body(provider: AiProvider, model: str, task: str) -> dict:
    adapter = llm._ADAPTERS[provider]
    _, _, body = adapter.request("k", model, "sys", [{"role": "user", "content": "hola"}], None, False, task)
    return body


def test_razonamiento_claude_cuando_familia_nueva_entonces_adaptativo_y_effort():
    chat = _body(AiProvider.ANTHROPIC, "claude-sonnet-5-5", "chat")
    assert chat["thinking"] == {"type": "adaptive"} and chat["output_config"] == {"effort": "medium"}
    assert chat["max_tokens"] == 16000 and "budget_tokens" not in json.dumps(chat)
    auto = _body(AiProvider.ANTHROPIC, "claude-haiku-5-5", "auto")
    assert "thinking" not in auto and auto["output_config"] == {"effort": "low"}


def test_razonamiento_claude_cuando_modelo_anterior_entonces_presupuesto_y_sin_effort():
    chat = _body(AiProvider.ANTHROPIC, "claude-haiku-4-5", "chat")
    assert chat["thinking"] == {"type": "enabled", "budget_tokens": llm.THINKING_BUDGET}
    assert chat["max_tokens"] > llm.THINKING_BUDGET and "output_config" not in chat
    assert "thinking" not in _body(AiProvider.ANTHROPIC, "claude-haiku-4-5", "auto")


def test_razonamiento_openai_gemini_y_nvidia():
    assert _body(AiProvider.OPENAI, "gpt-5", "chat")["reasoning_effort"] == "medium"
    assert _body(AiProvider.OPENAI, "gpt-5-mini", "auto")["reasoning_effort"] == "low"
    assert "reasoning_effort" not in _body(AiProvider.OPENAI, "gpt-4.1-mini", "chat")
    assert "thinkingConfig" in _body(AiProvider.GEMINI, "gemini-pro-latest", "chat")["generationConfig"]
    assert "thinkingConfig" not in _body(AiProvider.GEMINI, "gemini-3.5-flash", "auto")["generationConfig"]
    nvidia = _body(AiProvider.NVIDIA, "meta/llama-3.1-8b-instruct", "chat")
    assert "reasoning_effort" not in nvidia and nvidia["max_tokens"] > 0


def _sse(*events: dict) -> bytes:
    return "".join(f"data: {json.dumps(e)}\n\n" for e in events).encode()


def test_claude_cuando_razona_y_usa_herramienta_entonces_devuelve_el_bloque_de_razonamiento_firmado():
    bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        if len(bodies) == 1:
            return httpx.Response(200, content=_sse(
                {"type": "message_start", "message": {"usage": {"input_tokens": 10}}},
                {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": ""}},
                {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "Miro"}},
                {"type": "content_block_delta", "index": 0, "delta": {"type": "signature_delta", "signature": "f1"}},
                {"type": "content_block_start", "index": 1,
                 "content_block": {"type": "tool_use", "id": "t1", "name": "progresion"}},
                {"type": "content_block_delta", "index": 1,
                 "delta": {"type": "input_json_delta", "partial_json": "{}"}},
                {"type": "message_delta", "usage": {"output_tokens": 5}},
            ))  # fmt: skip
        return httpx.Response(200, content=_sse(
            {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
            {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Listo"}},
        ))  # fmt: skip

    chunks = list(llm.stream_chat(
        AiProvider.ANTHROPIC, "k", "claude-sonnet-5-5", "sys", [{"role": "user", "content": "hola"}],
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        tools=[llm.ToolSpec("progresion", "x", {"type": "object", "properties": {}})],
        executor=lambda call: ("Progresión", "{}"), task="chat",
    ))  # fmt: skip
    assert "".join(c.text for c in chunks) == "Listo"
    assistant = bodies[1]["messages"][1]
    assert assistant["role"] == "assistant"
    assert assistant["content"][0] == {"type": "thinking", "thinking": "Miro", "signature": "f1"}
    assert assistant["content"][1]["type"] == "tool_use"


# ─── Diario del entrenador ───────────────────────────────────────────────────


def _planned(session: Session, user: User, day: date) -> PlannedSession:
    p = PlannedSession(user_id=user.id, day=day, sport="running", title="Series 6×1000")
    session.add(p)
    session.commit()
    session.refresh(p)
    return p


def test_diario_cuando_anota_la_ia_entonces_va_al_contexto(session: Session, user: User):
    note = {"tipo": "aviso", "resumen": "Bajar la tirada a 16 km hasta desacople < 5 %"}
    _, text = ai_tools.execute(session, user.id, "anotar_recomendacion", note)
    assert json.loads(text)["ok"] is True
    block = coach_log.context_block(session, user.id)
    assert "DIARIO DEL ENTRENADOR" in block and "[aviso] Bajar la tirada a 16 km" in block
    _, bad = ai_tools.execute(session, user.id, "anotar_recomendacion", {"tipo": "otro", "resumen": "x"})
    assert "error" in json.loads(bad)


def test_diario_cuando_sesion_ajena_entonces_error(session: Session, user: User):
    from tests.social_fixtures import make_user

    otro = make_user(session, "otro_atleta", "Otro")
    planned = _planned(session, otro, date.today())
    _, text = ai_tools.execute(session, user.id, "anotar_recomendacion",
                               {"tipo": "prescripcion", "resumen": "x", "sesion_id": planned.id})  # fmt: skip
    assert "error" in json.loads(text)


def test_diario_cuando_acepta_propuesta_entonces_apunta_y_marca_resultado(session: Session, user: User, monkeypatch):
    from app.api import workouts

    monkeypatch.setattr(workouts, "queue_send", lambda *a, **k: None)
    tomorrow = date.today() + timedelta(days=1)
    planned = _planned(session, user, tomorrow)
    proposal = coach.propose(session, user.id, {"sesion_id": planned.id, "nuevo_titulo": "40' suaves",
                                                "motivo": "HRV baja"})  # fmt: skip
    coach.decide(session, user.id, proposal.id, True)
    row = session.exec(select(CoachLog).where(CoachLog.user_id == user.id)).one()
    assert row.kind == "prescripcion" and row.related_session_id == planned.id and "HRV baja" in row.summary
    # Pasa el día sin hacerla: ignorada.
    coach_log.update_outcomes(session, user.id, tomorrow + timedelta(days=1))
    session.refresh(row)
    assert row.outcome == "ignorada"
    assert "→ ignorada" in coach_log.context_block(session, user.id, tomorrow + timedelta(days=1))


def test_diario_cuando_rechaza_entonces_no_apunta(session: Session, user: User):
    planned = _planned(session, user, date.today() + timedelta(days=1))
    proposal = coach.propose(session, user.id, {"sesion_id": planned.id, "nuevo_titulo": "Otra", "motivo": "x"})
    coach.decide(session, user.id, proposal.id, False)
    assert session.exec(select(CoachLog)).all() == []
    assert session.get(PlanProposal, proposal.id).status == "rejected"


# ─── Resumen de conversación y chat ──────────────────────────────────────────


def _conversation(session: Session, user: User, n: int) -> ChatConversation:
    conv = ChatConversation(user_id=user.id, title="Larga")
    session.add(conv)
    session.commit()
    for i in range(n):
        session.add(ChatMessage(conversation_id=conv.id, role="user" if i % 2 == 0 else "assistant",
                                content=f"mensaje {i}"))  # fmt: skip
    session.commit()
    session.refresh(conv)
    return conv


def test_resumen_cuando_conversacion_larga_entonces_resume_con_modelo_automatico_y_reutiliza(
    session: Session, user: User, monkeypatch
):
    config = _config(session, user)
    calls: list[tuple] = []

    def fake_stream(provider, key, model, system, history, **kw):
        calls.append((model, kw.get("task"), history[0]["content"]))
        yield llm.Chunk(text="- Preguntó por su 10K")

    monkeypatch.setattr(llm, "stream_chat", fake_stream)
    conv = _conversation(session, user, 30)
    ids = [m.id for m in session.exec(select(ChatMessage).order_by(ChatMessage.id)).all()]
    first_kept = ids[10]
    assert coach_log.summarize_history(session, conv, config, first_kept) == "- Preguntó por su 10K"
    assert calls[0][0] == "claude-haiku-5-5" and calls[0][1] == "auto"
    assert "mensaje 9" in calls[0][2] and "mensaje 10" not in calls[0][2]
    # Con el mismo corte se reutiliza; sin corte no hace falta.
    assert coach_log.summarize_history(session, conv, config, first_kept) == "- Preguntó por su 10K"
    assert len(calls) == 1
    assert coach_log.summarize_history(session, conv, config, None) == ""
    # Al avanzar, se amplía partiendo del resumen anterior y solo con lo nuevo.
    coach_log.summarize_history(session, conv, config, ids[12])
    assert "RESUMEN ANTERIOR" in calls[1][2] and "mensaje 11" in calls[1][2] and "mensaje 3" not in calls[1][2]


def test_chat_cuando_pregunta_entonces_prompt_nuevo_diagnostico_diario_y_tarea_chat(client, session, user, monkeypatch):
    from app.api import ai as ai_api

    _config(session, user)
    seen: dict = {}

    def fake_stream(provider, key, model, system, history, tools=None, executor=None, task="auto"):
        seen.update(system=system, task=task, model=model, tools=[t.name for t in tools])
        yield llm.Chunk(text="Mantén la sesión.")

    monkeypatch.setattr(ai_api, "stream_chat", fake_stream)
    res = client.post("/api/v1/chat", json={"message": "¿Qué hago hoy?"}, headers=auth(user))
    assert res.status_code == 200 and "event: done" in res.text
    assert seen["task"] == "chat" and seen["model"] == "claude-sonnet-5-5"
    for part in ("CÓMO RAZONAS", "MODO CHEQUEO DEL DÍA", "DIAGNÓSTICO DEL ENTRENADOR", "DIARIO DEL ENTRENADOR",
                 "LO QUE SÉ DEL ATLETA"):  # fmt: skip
        assert part in seen["system"], part
    assert "anotar_recomendacion" in seen["tools"]


def test_proveedores_cuando_guarda_modelo_automatico_entonces_lo_comprueba_y_devuelve(
    client, session, user, monkeypatch
):
    from app.api import ai as ai_api

    _config(session, user)
    checked: list[str] = []
    monkeypatch.setattr(ai_api, "check_model", lambda provider, key, model: checked.append(model))
    body = {"model": "claude-sonnet-5-5", "auto_model": "claude-haiku-4-5", "enabled": True}
    res = client.put("/api/v1/ai/providers/anthropic", json=body, headers=auth(user))
    assert res.status_code == 200, res.text
    assert checked == ["claude-haiku-4-5"]  # el del chat no cambió
    anth = next(p for p in res.json()["providers"] if p["provider"] == "anthropic")
    assert anth["auto_model"] == "claude-haiku-4-5"
    assert (
        anth["recommended_chat_model"] == "claude-sonnet-5-5" and anth["recommended_auto_model"] == "claude-haiku-5-5"
    )
    # Vacío = vuelve al recomendado.
    res = client.put("/api/v1/ai/providers/anthropic", json=body | {"auto_model": None}, headers=auth(user))
    assert next(p for p in res.json()["providers"] if p["provider"] == "anthropic")["auto_model"] is None
