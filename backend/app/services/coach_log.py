"""
Diario del entrenador y memoria de la conversación.

- **Diario** (`CoachLog`): lo importante que ha recomendado o prescrito el entrenador. Se apunta al aceptar
  una propuesta del plan y con la herramienta `anotar_recomendacion`. Las últimas entradas van en el contexto
  para que haga seguimiento y no repita consejos. El resultado (cumplida / ignorada) se deduce solo de la
  sesión del plan relacionada.
- **Resumen de conversación**: al pasar de `HISTORY_MESSAGES` mensajes, lo anterior se resume con el modelo
  automático (barato) en lugar de perderse; el resumen se guarda en la conversación y se rehace solo cuando
  hay mensajes nuevos que añadir.
"""

import logging
from datetime import date

from sqlmodel import Session, col, select

from app.models import AiProvider, AiProviderConfig, ChatConversation, ChatMessage, CoachLog, PlannedSession

logger = logging.getLogger(__name__)

KINDS = ("recomendacion", "prescripcion", "aviso")
CONTEXT_ENTRIES = 10
MAX_ENTRIES = 400
HISTORY_MESSAGES = 20  # mensajes que se reenvían enteros; lo anterior va resumido
SUMMARY_CHARS = 1800

SUMMARY_PROMPT = """\
Resume la parte antigua de una conversación entre un atleta y su entrenador en KTrain para que el entrenador
pueda seguirla. Español de España, en tercera persona, como máximo 12 viñetas cortas: qué preguntó, qué datos
salieron (con cifras), qué le recomendó o propuso el entrenador y qué quedó pendiente. Nada de introducciones."""


def add(session: Session, user_id: int, kind: str, summary: str, related_session_id: int | None = None,
        day: date | None = None) -> CoachLog:  # fmt: skip
    """
    Apunta una entrada en el diario.

    Raises:
        ValueError: tipo desconocido o texto vacío.
    """
    summary = " ".join((summary or "").split())[:200]
    if kind not in KINDS:
        raise ValueError(f"Tipo desconocido: usa uno de {', '.join(KINDS)}.")
    if not summary:
        raise ValueError("La anotación está vacía.")
    # El diario no crece sin límite: se borran las entradas más antiguas.
    ids = session.exec(
        select(CoachLog.id).where(CoachLog.user_id == user_id).order_by(col(CoachLog.id).desc()).offset(MAX_ENTRIES - 1)
    ).all()
    for old in ids:
        session.delete(session.get(CoachLog, old))
    row = CoachLog(user_id=user_id, day=day or date.today(), kind=kind, summary=summary,
                   related_session_id=related_session_id)  # fmt: skip
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def update_outcomes(session: Session, user_id: int, today: date | None = None) -> int:
    """Marca como cumplidas o ignoradas las entradas cuya sesión del plan ya se hizo o ya pasó."""
    today = today or date.today()
    rows = session.exec(
        select(CoachLog).where(
            CoachLog.user_id == user_id, col(CoachLog.related_session_id).is_not(None), col(CoachLog.outcome).is_(None)
        )
    ).all()
    changed = 0
    for row in rows:
        planned = session.get(PlannedSession, row.related_session_id)
        if planned is None:
            continue
        if planned.activity_id is not None:
            row.outcome = "cumplida"
        elif planned.day < today:
            row.outcome = "ignorada"
        else:
            continue
        session.add(row)
        changed += 1
    if changed:
        session.commit()
    return changed


def entries(session: Session, user_id: int, limit: int = CONTEXT_ENTRIES) -> list[CoachLog]:
    return list(
        session.exec(
            select(CoachLog).where(CoachLog.user_id == user_id).order_by(col(CoachLog.id).desc()).limit(limit)
        ).all()
    )


def context_block(session: Session, user_id: int, today: date | None = None) -> str:
    """«DIARIO DEL ENTRENADOR»: las últimas entradas con su resultado, de la más reciente a la más antigua."""
    update_outcomes(session, user_id, today)
    rows = entries(session, user_id)
    if not rows:
        return "DIARIO DEL ENTRENADOR: vacío (aún no has anotado recomendaciones)."
    lines = ["DIARIO DEL ENTRENADOR (lo que ya le has dicho; haz seguimiento, no lo repitas):"]
    for r in rows:
        outcome = f" → {r.outcome}" if r.outcome else ""
        lines.append(f"- {r.day.strftime('%d/%m')} [{r.kind}] {r.summary}{outcome}")
    return "\n".join(lines)


def tool_anotar(session: Session, user_id: int, args: dict) -> tuple[str, dict]:
    """Herramienta del modelo: apunta una recomendación, prescripción o aviso importante."""
    from app.services.ai_tools import ToolError

    related = args.get("sesion_id")
    if related is not None:
        planned = session.get(PlannedSession, related)
        if planned is None or planned.user_id != user_id:
            raise ToolError("No existe esa sesión del plan.")
    try:
        row = add(session, user_id, str(args.get("tipo") or "recomendacion"), str(args.get("resumen") or ""),
                  related)  # fmt: skip
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    return f"Anotado en el diario: {row.summary[:50]}", {"ok": True, "id": row.id}


# ─── Resumen de conversaciones largas ────────────────────────────────────────


def _summarize(config: AiProviderConfig, previous: str | None, messages: list[ChatMessage]) -> str | None:
    from app.core.crypto import decrypt_secret
    from app.services.llm import LLMError, model_for, stream_chat

    provider = AiProvider(config.provider)
    text = "\n\n".join(f"{'ATLETA' if m.role == 'user' else 'ENTRENADOR'}: {m.content[:1500]}" for m in messages)
    if previous:
        text = f"RESUMEN ANTERIOR:\n{previous}\n\nCONTINUACIÓN:\n{text}"
    model = model_for(provider, config.model, config.auto_model, "auto")
    try:
        parts = [c.text for c in stream_chat(provider, decrypt_secret(config.key_enc), model, SUMMARY_PROMPT,
                                             [{"role": "user", "content": text}], task="auto") if c.text]  # fmt: skip
    except LLMError as exc:
        logger.warning("No se pudo resumir la conversación", extra={"status": exc.status})
        return None
    summary = "".join(parts).strip()
    return summary[:SUMMARY_CHARS] or None


def summarize_history(session: Session, conversation: ChatConversation, config: AiProviderConfig,
                      first_kept_id: int | None) -> str:  # fmt: skip
    """
    Resumen de los mensajes anteriores a `first_kept_id` (el primero que se reenvía entero). Se reutiliza el
    guardado si ya los cubre; si no, se amplía con el modelo automático. Devuelve "" si no hace falta o falla.
    """
    if first_kept_id is None:
        return ""
    older = list(
        session.exec(
            select(ChatMessage)
            .where(ChatMessage.conversation_id == conversation.id, ChatMessage.id < first_kept_id)
            .order_by(col(ChatMessage.id))
        ).all()
    )
    if not older:
        return ""
    last_id = older[-1].id
    if conversation.summary and conversation.summary_upto_id == last_id:
        return conversation.summary
    pending = [m for m in older if conversation.summary_upto_id is None or m.id > conversation.summary_upto_id]
    previous = conversation.summary if conversation.summary_upto_id is not None else None
    summary = _summarize(config, previous, pending)
    if summary is None:
        return conversation.summary or ""
    conversation.summary, conversation.summary_upto_id = summary, last_id
    session.add(conversation)
    session.commit()
    return summary
