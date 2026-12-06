"""
Chequeo de la mañana: antes de entrenar, el entrenador mira cómo has amanecido y decide qué hacer con la sesión
de hoy (mantener, suavizar, cambiar o descansar).

- Se lanza tras la primera sincronización del día (desde las 5:00 locales) o, si no hay, a las 9:00 locales
  (tarea periódica). Solo con el análisis automático activado y una IA configurada. Como mucho uno al día.
- Con el semáforo de recuperación de `coach_briefing` y la sesión planificada de hoy. Sin sesión hoy, o con el
  semáforo en verde, no se llama al modelo (ahorra saldo): se mantiene tal cual.
- Con ámbar o rojo, el modelo automático (barato) responde en JSON; se valida y, si propone un cambio, se crea
  una `PlanProposal` que la persona acepta o rechaza en Hoy. Si la respuesta no es válida, no se hace nada.
- El resultado se apunta en el diario (`CoachLog`, tipo «aviso», con el prefijo `PREFIX`), que es también lo
  que lee el endpoint del chequeo de hoy (no hace falta tabla nueva).
- Recalibrado: si las zonas vigentes tienen más de 8 semanas, se propone convertir un rodaje suave de los
  próximos 7 días en un test de `performance_tests.PROTOCOLS` (como propuesta, nunca aplicado).
"""

import contextlib
import json
import logging
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

import redis
from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlmodel import Session, col, select

from app.core.config import get_settings
from app.core.crypto import decrypt_secret
from app.models import AiProvider, CoachLog, PlannedBlock, PlannedSession, PlanProposal, User, UserStatus
from app.schemas.plan import BlockIn
from app.services import activity_review, coach, coach_briefing, coach_log, coach_prompts, modules, zones
from app.services.llm import LLMError, model_for, stream_chat
from app.services.performance_tests import PROTOCOLS

logger = logging.getLogger(__name__)

PREFIX = "Chequeo de la mañana"
TEST_PREFIX = "Recalibrado"
SYNC_FROM_HOUR = 5  # antes, la sincronización aún no trae el sueño de la noche
FALLBACK_HOUR = 9
ZONES_MAX_AGE = timedelta(weeks=8)
TEST_PROTOCOL = "run_30min"  # ritmo y FC de umbral: lo que necesitan las zonas de carrera
TEST_COOLDOWN = timedelta(days=14)  # tras proponer un test, no se insiste en dos semanas
RECHECK_SECONDS = 2 * 3600
HARD_KINDS = {"threshold", "intervals", "long", "test", "race", "tempo"}
EASY_KINDS = {None, "easy", "recovery"}
Decision = Literal["mantener", "suavizar", "cambiar", "descansar"]
DECISIONS: tuple[str, ...] = ("mantener", "suavizar", "cambiar", "descansar")

JSON_RULES = """\
FORMATO DE SALIDA (obligatorio): responde SOLO con un objeto JSON, sin texto antes ni después y sin herramientas:
{"decision": "mantener" | "suavizar" | "cambiar" | "descansar",
 "mensaje": "1-2 frases de tú para la tarjeta de Hoy: el motivo con sus cifras (HRV, sueño, FC en reposo,
             frescura…) y lo que propones. Máximo 180 caracteres.",
 "nuevo_titulo": "título de la sesión nueva (si suavizas o cambias)",
 "notas": "cómo hacerla con sus ritmos o FC y el plan B (si suavizas o cambias)",
 "bloques": [{"kind": "warmup|steady|interval|recovery|cooldown", "duration_s": 2700, "distance_m": null,
              "repeat": 1, "recovery_duration_s": null}]}
- mantener: la sesión sigue igual (no pongas nuevo_titulo, notas ni bloques).
- suavizar: misma sesión, menos volumen o intensidad. cambiar: otra sesión (p. ej. series → rodaje suave).
- descansar: hoy nada (o movilidad); no pongas bloques.
- Ejemplo de mensaje: «Tu HRV está un 18 % por debajo de lo normal y has dormido 5 h 40. Te propongo cambiar las
  series por 45' suaves.»"""


class CheckAnswer(BaseModel):
    """Respuesta del modelo, validada antes de tocar nada."""

    decision: Decision
    mensaje: str = Field(min_length=10, max_length=400)
    nuevo_titulo: str | None = Field(default=None, max_length=255)
    notas: str | None = Field(default=None, max_length=2000)
    bloques: list[BlockIn] | None = Field(default=None, max_length=30)

    @field_validator("mensaje")
    @classmethod
    def _one_line(cls, v: str) -> str:
        return " ".join(v.split())


@dataclass
class CheckResult:
    """Lo que ha pasado en un chequeo (para la tarea y los tests)."""

    status: str  # hecho | omitido
    detail: str
    decision: str | None = None
    proposal_id: int | None = None


# ─── Elegibilidad y fechas ───────────────────────────────────────────────────


def _tz(session: Session, user_id: int) -> ZoneInfo:
    from app.services.notifications import get_prefs

    try:
        return ZoneInfo(get_prefs(session, user_id).timezone)
    except Exception:  # noqa: BLE001 - zona horaria inválida: la de por defecto
        return ZoneInfo("Europe/Madrid")


def local_now(session: Session, user_id: int, now: datetime | None = None) -> datetime:
    return (now or datetime.now(UTC)).astimezone(_tz(session, user_id))


def eligible(session: Session, user_id: int) -> bool:
    """Módulo de IA activo, análisis automático activado y una IA configurada."""
    if not modules.enabled(session, "ia", user_id):
        return False
    if not activity_review.get_settings(session, user_id).enabled:
        return False
    return activity_review.active_config(session, user_id) is not None


def today_entry(session: Session, user_id: int, day: date) -> CoachLog | None:
    """La anotación del chequeo de `day` en el diario (si ya se hizo)."""
    return session.exec(
        select(CoachLog)
        .where(CoachLog.user_id == user_id, CoachLog.kind == "aviso", CoachLog.day == day,
               col(CoachLog.summary).startswith(PREFIX))
        .order_by(col(CoachLog.id).desc())
    ).first()  # fmt: skip


def parse_entry(entry: CoachLog) -> tuple[str | None, str]:
    """(decisión, mensaje) de una anotación «Chequeo de la mañana · decisión: mensaje»."""
    m = re.match(rf"^{PREFIX} · (\w+): (.*)$", entry.summary)
    return (m.group(1), m.group(2)) if m and m.group(1) in DECISIONS else (None, entry.summary)


def todays_session(session: Session, user_id: int, day: date) -> PlannedSession | None:
    """La sesión de hoy aún sin hacer (la de más calidad si hay varias)."""
    rows = session.exec(
        select(PlannedSession)
        .where(PlannedSession.user_id == user_id, PlannedSession.day == day, col(PlannedSession.activity_id).is_(None))
        .order_by(col(PlannedSession.id))
    ).all()
    return next((s for s in rows if s.session_kind in HARD_KINDS), rows[0] if rows else None)


# ─── Marca de «ya revisado hoy» (sin modelo) ─────────────────────────────────


def _redis() -> redis.Redis | None:
    if get_settings().app_env == "test":
        return None
    try:
        return redis.Redis.from_url(get_settings().redis_url, socket_timeout=2, decode_responses=True)
    except redis.RedisError:
        return None


def _mark_key(user_id: int, day: date) -> str:
    return f"morning-check:{user_id}:{day.isoformat()}"


def _claim(user_id: int, day: date, seconds: int = RECHECK_SECONDS) -> bool:
    """
    Reserva el chequeo (evita dos a la vez y repetir el cálculo en cada sincronización). Sin llamar al modelo
    la marca dura `RECHECK_SECONDS` (el semáforo puede cambiar con datos nuevos); tras llamarlo, todo el día.
    Sin Redis manda solo el diario.
    """
    cache = _redis()
    if cache is None:
        return True
    with contextlib.suppress(redis.RedisError):
        return bool(cache.set(_mark_key(user_id, day), "1", nx=True, ex=seconds))
    return True


def _close_day(user_id: int, day: date) -> None:
    """Tras llamar al modelo (bien o mal) no se vuelve a llamar ese día: como mucho uno al día."""
    cache = _redis()
    if cache is not None:
        with contextlib.suppress(redis.RedisError):
            cache.set(_mark_key(user_id, day), "1", ex=36 * 3600)


# ─── Modelo ──────────────────────────────────────────────────────────────────


def _block_text(b: PlannedBlock) -> str:
    size = f"{round(b.duration_s / 60)}'" if b.duration_s else f"{round(b.distance_m or 0)} m"
    rep = f"{b.repeat}×" if b.repeat and b.repeat > 1 else ""
    rec = f" (rec. {round(b.recovery_duration_s)} s)" if b.recovery_duration_s else ""
    return f"{rep}{size} {b.kind}{rec}"


def session_text(session: Session, planned: PlannedSession) -> str:
    blocks = session.exec(
        select(PlannedBlock).where(PlannedBlock.session_id == planned.id).order_by(col(PlannedBlock.position))
    ).all()
    lines = [f"SESIÓN PLANIFICADA HOY (id {planned.id}): «{planned.title}» — {planned.sport}"
             + (f", tipo {planned.session_kind}" if planned.session_kind else "")]  # fmt: skip
    if blocks:
        lines.append("Bloques: " + " + ".join(_block_text(b) for b in blocks))
    if planned.notes:
        lines.append(f"Notas: {planned.notes[:500]}")
    return "\n".join(lines)


def week_text(session: Session, user_id: int, day: date) -> str:
    rows = session.exec(
        select(PlannedSession)
        .where(
            PlannedSession.user_id == user_id, PlannedSession.day > day, PlannedSession.day <= day + timedelta(days=6)
        )
        .order_by(col(PlannedSession.day))
    ).all()
    if not rows:
        return "RESTO DE LA SEMANA: sin sesiones planificadas."
    return "RESTO DE LA SEMANA:\n" + "\n".join(f"- {s.day.strftime('%a %d/%m')}: {s.title}" for s in rows)


def parse_answer(text: str) -> CheckAnswer | None:
    """Saca el primer objeto JSON de la respuesta (con o sin ```json) y lo valida; None si no sirve."""
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if not m:
        return None
    try:
        answer = CheckAnswer.model_validate(json.loads(m.group(0)))
    except (ValueError, ValidationError):
        return None
    if answer.decision in ("suavizar", "cambiar") and not (answer.nuevo_titulo or answer.notas or answer.bloques):
        return None  # dice que cambia pero no dice qué
    return answer


def ask_model(session: Session, user_id: int, planned: PlannedSession, brief: dict, day: date) -> CheckAnswer | None:
    """Pregunta al modelo automático qué hacer con la sesión de hoy. None si falla o responde mal."""
    config = activity_review.active_config(session, user_id)
    if config is None:
        return None
    provider = AiProvider(config.provider)
    model = model_for(provider, config.model, config.auto_model, "auto")
    context = "\n\n".join([
        coach_briefing.format_briefing(brief),
        session_text(session, planned),
        week_text(session, user_id, day),
        coach.context_block(session, user_id, day),
        coach_log.context_block(session, user_id, day),
    ])  # fmt: skip
    system = coach_prompts.system_prompt(context, "chequeo", JSON_RULES)
    question = f"Hoy es {day.strftime('%d/%m/%Y')}. ¿Qué hago con la sesión de hoy?"
    try:
        text = "".join(
            c.text for c in stream_chat(provider, decrypt_secret(config.key_enc), model, system,
                                        [{"role": "user", "content": question}], task="auto") if c.text
        )  # fmt: skip
    except LLMError as exc:
        logger.warning("Chequeo de la mañana: error del proveedor", extra={"status": exc.status})
        return None
    answer = parse_answer(text)
    if answer is None:
        logger.warning("Chequeo de la mañana: respuesta no válida del modelo")
    return answer


def _propose(session: Session, user_id: int, planned: PlannedSession, answer: CheckAnswer, day: date) -> PlanProposal:
    if answer.decision == "descansar":
        args = {"sesion_id": planned.id, "nuevo_titulo": answer.nuevo_titulo or "Descanso",
                "notas": answer.notas or answer.mensaje, "motivo": answer.mensaje}  # fmt: skip
    else:
        args = {"sesion_id": planned.id, "nuevo_titulo": answer.nuevo_titulo, "notas": answer.notas,
                "bloques": [b.model_dump() for b in answer.bloques or []], "motivo": answer.mensaje}  # fmt: skip
    row = coach.propose(session, user_id, args, day)
    if answer.decision == "descansar":
        row.change = {**row.change, "blocks": []}  # al aceptar, la sesión se queda sin bloques
        session.add(row)
        session.commit()
        session.refresh(row)
    return row


# ─── Recalibrado de zonas ────────────────────────────────────────────────────


def zones_age(session: Session, user_id: int, day: date) -> timedelta | None:
    row = zones.latest_zones(session, user_id)
    return None if row is None else day - row.valid_from


def _test_proposals(session: Session, user_id: int) -> list[PlanProposal]:
    rows = session.exec(
        select(PlanProposal).where(PlanProposal.user_id == user_id).order_by(col(PlanProposal.id).desc()).limit(50)
    ).all()
    return [p for p in rows if (p.change or {}).get("test_protocol")]


def test_slot(session: Session, user_id: int, day: date) -> PlannedSession | None:
    """
    Rodaje suave de carrera en los próximos 7 días (desde mañana) sin sesión dura el día antes ni el de después.
    Es el «hueco» donde cabe un test: la propuesta necesita una sesión existente que cambiar.
    """
    rows = session.exec(
        select(PlannedSession)
        .where(
            PlannedSession.user_id == user_id, PlannedSession.day > day, PlannedSession.day <= day + timedelta(days=8)
        )
        .order_by(col(PlannedSession.day))
    ).all()
    hard_days = {s.day for s in rows if s.session_kind in HARD_KINDS}
    for s in rows:
        if s.day > day + timedelta(days=7) or s.activity_id is not None or s.test_protocol:
            continue
        if s.sport != "running" or s.session_kind not in EASY_KINDS:
            continue
        if {s.day - timedelta(days=1), s.day + timedelta(days=1)} & hard_days:
            continue
        return s
    return None


def maybe_recalibrate(session: Session, user_id: int, day: date, brief: dict | None = None) -> PlanProposal | None:
    """
    Zonas de más de 8 semanas → propone un test en un rodaje suave de la semana (nunca lo aplica).
    No insiste si ya hay un test planificado o propuesto en las dos últimas semanas, ni con carrera cerca.
    """
    age = zones_age(session, user_id, day)
    if age is None or age <= ZONES_MAX_AGE:
        return None
    goal = (brief or {}).get("objetivo")
    if goal and (goal.get("dias") or 99) <= 10:
        return None  # a menos de 10 días de la carrera no se mete un test
    since = datetime.now(UTC) - TEST_COOLDOWN
    for p in _test_proposals(session, user_id):
        created = p.created_at if p.created_at.tzinfo else p.created_at.replace(tzinfo=UTC)
        if p.status == "pending" or created >= since:
            return None
    planned_test = session.exec(
        select(PlannedSession.id).where(
            PlannedSession.user_id == user_id, col(PlannedSession.test_protocol).is_not(None),
            PlannedSession.day >= day, col(PlannedSession.activity_id).is_(None))
    ).first()  # fmt: skip
    if planned_test is not None:
        return None
    recent_notice = session.exec(
        select(CoachLog.id).where(CoachLog.user_id == user_id, CoachLog.day >= day - TEST_COOLDOWN,
                                  col(CoachLog.summary).startswith(TEST_PREFIX))
    ).first()  # fmt: skip
    if recent_notice is not None:
        return None
    slot = test_slot(session, user_id, day)
    protocol = PROTOCOLS[TEST_PROTOCOL]
    weeks = age.days // 7
    reason = (f"Tus zonas tienen {weeks} semanas: un test ({protocol.label}) las pone al día. "
              f"{protocol.how}")[:500]  # fmt: skip
    if slot is None:
        coach_log.add(session, user_id, "aviso",
                      f"{TEST_PREFIX}: zonas de {weeks} semanas; busca un hueco para el test «{protocol.label}».",
                      day=day)  # fmt: skip
        return None
    row = coach.propose(session, user_id, {
        "sesion_id": slot.id, "nuevo_titulo": f"Test: {protocol.label}", "notas": protocol.how,
        "bloques": protocol.template, "motivo": reason,
    }, day)  # fmt: skip
    row.change = {**row.change, "test_protocol": protocol.key}
    session.add(row)
    session.commit()
    session.refresh(row)
    coach_log.add(session, user_id, "aviso",
                  f"{TEST_PREFIX}: zonas de {weeks} semanas; propuesto «{protocol.label}» el "
                  f"{slot.day.strftime('%d/%m')}.", slot.id, day)  # fmt: skip
    return row


# ─── Chequeo ─────────────────────────────────────────────────────────────────


def run(session: Session, user_id: int, now: datetime | None = None, force_day: date | None = None) -> CheckResult:
    """
    Chequeo de la mañana de una persona (idempotente: como mucho uno al día).

    Returns:
        CheckResult con `status` «hecho» u «omitido» y el motivo.
    """
    if not eligible(session, user_id):
        return CheckResult("omitido", "sin análisis automático o sin IA")
    day = force_day or local_now(session, user_id, now).date()
    if today_entry(session, user_id, day) is not None:
        return CheckResult("omitido", "ya hecho hoy")
    if not _claim(user_id, day):
        return CheckResult("omitido", "en curso o ya revisado")
    brief = coach_briefing.briefing(session, user_id, day)
    try:
        maybe_recalibrate(session, user_id, day, brief)
    except Exception:  # noqa: BLE001 - el recalibrado es secundario
        session.rollback()
        logger.exception("Chequeo de la mañana: fallo al proponer el test de recalibrado")
    planned = todays_session(session, user_id, day)
    light = brief["recuperacion"]["semaforo"]
    if planned is None:
        return CheckResult("omitido", "sin sesión hoy")
    if light == "verde":
        return CheckResult("omitido", "semáforo verde: se mantiene")  # sin modelo: ahorra saldo
    answer = ask_model(session, user_id, planned, brief, day)
    _close_day(user_id, day)
    if answer is None:
        return CheckResult("omitido", "el modelo no respondió bien")
    proposal_id = None
    if answer.decision != "mantener":
        try:
            proposal_id = _propose(session, user_id, planned, answer, day).id
        except coach.CoachError as exc:
            logger.warning("Chequeo de la mañana: propuesta no válida", extra={"error": str(exc)[:120]})
            session.rollback()
            return CheckResult("omitido", "propuesta no válida")
    coach_log.add(session, user_id, "aviso", f"{PREFIX} · {answer.decision}: {answer.mensaje}", planned.id, day)
    return CheckResult("hecho", light, answer.decision, proposal_id)


def due_after_sync(session: Session, user_id: int, now: datetime | None = None) -> bool:
    """¿Hay que lanzar el chequeo tras esta sincronización? (desde las 5:00 locales, si aún no se hizo)."""
    local = local_now(session, user_id, now)
    if local.hour < SYNC_FROM_HOUR or not eligible(session, user_id):
        return False
    return today_entry(session, user_id, local.date()) is None


def enqueue_after_sync(session: Session, user_id: int) -> bool:
    """Enganche de la sincronización y la importación: encola el chequeo si toca (nunca rompe nada)."""
    try:
        if not due_after_sync(session, user_id):
            return False
        from app.tasks.coach import morning_check_task

        morning_check_task.apply_async(args=[user_id], argsrepr="(chequeo)")
        return True
    except Exception:  # noqa: BLE001 - el chequeo es secundario
        session.rollback()
        return False


def due_users(session: Session, now: datetime | None = None) -> list[int]:
    """Personas a las que ya les toca el chequeo de respaldo (9:00 locales) y aún no lo tienen hoy."""
    from app.models import AiProviderConfig, AiReviewSettings

    ids = session.exec(
        select(User.id)
        .join(AiProviderConfig, AiProviderConfig.user_id == User.id)
        .join(AiReviewSettings, AiReviewSettings.user_id == User.id)
        .where(User.status == UserStatus.ACTIVE, col(AiProviderConfig.enabled), col(AiReviewSettings.enabled))
        .distinct()
    ).all()
    out = []
    for uid in ids:
        local = local_now(session, uid, now)
        if local.hour >= FALLBACK_HOUR and modules.enabled(session, "ia", uid) and \
                today_entry(session, uid, local.date()) is None:  # fmt: skip
            out.append(uid)
    return out


# ─── Lo que ve la persona ────────────────────────────────────────────────────


def today_view(session: Session, user_id: int, now: datetime | None = None) -> dict:
    """Chequeo de hoy para la tarjeta: decisión, mensaje, propuesta pendiente y test de recalibrado."""
    day = local_now(session, user_id, now).date()
    entry = today_entry(session, user_id, day)
    decision, message, proposal = None, None, None
    if entry is not None:
        decision, message = parse_entry(entry)
        if entry.related_session_id is not None:
            proposal = session.exec(
                select(PlanProposal)
                .where(PlanProposal.user_id == user_id, PlanProposal.planned_session_id == entry.related_session_id)
                .order_by(col(PlanProposal.id).desc())
            ).first()
            if proposal is not None and (proposal.change or {}).get("test_protocol"):
                proposal = None
    test = next((p for p in _test_proposals(session, user_id) if p.status == "pending"), None)
    return {"day": day, "decision": decision, "message": message, "proposal": proposal, "test_proposal": test}
