"""Tramos en segundo plano: buscar pasadas antiguas por un tramo nuevo y proponer recorridos populares."""

from sqlmodel import Session

from app.core.db import engine
from app.models import Segment
from app.services import route_challenges, segments
from app.tasks.celery_app import celery_app


@celery_app.task(name="segments.backfill")
def backfill_task(segment_id: int) -> int:
    """Pasadas de todas las personas con perfil social por un tramo recién creado."""
    with Session(engine) as session:
        seg = session.get(Segment, segment_id)
        return segments.backfill_segment(session, seg) if seg and seg.status == "active" else 0


@celery_app.task(name="segments.popular")
def popular_task() -> int:
    """Cada lunes: recorridos repetidos por al menos 5 personas con consentimiento → tramo automático."""
    with Session(engine) as session:
        return segments.popular_segments(session)


@celery_app.task(name="segments.close_challenges")
def close_challenges_task() -> int:
    """Cada hora: cierra los retos con recorrido vencidos y avisa 2 días antes del final."""
    with Session(engine) as session:
        return route_challenges.close_expired(session)
