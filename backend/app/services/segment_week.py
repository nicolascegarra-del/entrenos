"""
Tramo de la semana y logros de tramos.

- Tramo de la semana: cada persona tiene el suyo, el tramo con más pasadas recientes cerca de donde
  entrena (radio de 25 km desde el inicio de sus últimas actividades con GPS). Se calcula con los datos
  hasta el lunes, así que no cambia en toda la semana, y evita repetir el de la semana anterior.
  Clasificación solo de esa semana y cierre el domingo con un aviso a quien lo ha recorrido.
- Logros: primer tramo, 10 récords personales, top 10 en un tramo concurrido y leyenda local.
"""

import hashlib
import logging
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import func
from sqlmodel import Session, col, select

from app.models import Activity, ActivityStream, Segment, SegmentEffort, SocialProfile
from app.services import segments as seg_svc
from app.services import social
from app.services.routes import haversine

logger = logging.getLogger(__name__)

RADIUS_M = 25_000
RECENT_DAYS = 60
RECENT_ACTIVITIES = 30
POPULAR_DAYS = 28
TOP10_MIN_PEOPLE = 20
PR_GOAL = 10


def monday_of(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _week_start(day: date) -> datetime:
    """Medianoche de Madrid del día `day`, en UTC."""
    return datetime.combine(day, time(), social.TZ).astimezone(UTC)


def _home_points(session: Session, user_id: int, before: datetime) -> list[tuple[float, float]]:
    """Punto de inicio de las últimas actividades con GPS de la persona (solo para elegir tramos cerca)."""
    acts = session.exec(
        select(Activity.id)
        .where(Activity.user_id == user_id, Activity.start_time < before,
               Activity.start_time >= before - timedelta(days=RECENT_DAYS))
        .order_by(col(Activity.start_time).desc())
        .limit(RECENT_ACTIVITIES)
    ).all()  # fmt: skip
    if not acts:
        return []
    firsts: dict[int, dict[str, float]] = {}
    for aid, channel, value in session.exec(
        select(ActivityStream.activity_id, ActivityStream.channel, ActivityStream.values[1])  # type: ignore[index]
        .where(col(ActivityStream.activity_id).in_(acts), col(ActivityStream.channel).in_(("lat", "lon")))
    ).all():  # fmt: skip
        if value is not None:
            firsts.setdefault(aid, {})[channel] = value
    return [(v["lat"], v["lon"]) for v in firsts.values() if "lat" in v and "lon" in v]


def _pick(session: Session, user_id: int, monday: date, exclude: int | None = None) -> Segment | None:
    start = _week_start(monday)
    points = _home_points(session, user_id, start)
    if not points:
        return None
    lat_m, lon_m = 0.23, 0.33  # ~25 km en latitudes de España
    min_lat, max_lat = min(p[0] for p in points) - lat_m, max(p[0] for p in points) + lat_m
    min_lon, max_lon = min(p[1] for p in points) - lon_m, max(p[1] for p in points) + lon_m
    near = [
        s
        for s in session.exec(
            select(Segment).where(
                Segment.status == "active",
                Segment.min_lat <= max_lat,
                Segment.max_lat >= min_lat,
                Segment.min_lon <= max_lon,
                Segment.max_lon >= min_lon,
            )
        ).all()  # fmt: skip
        if s.polyline and any(haversine((p[0], p[1]), (s.polyline[0][0], s.polyline[0][1])) <= RADIUS_M for p in points)
    ]
    if not near:
        return None
    counts = dict(session.exec(
        select(SegmentEffort.segment_id, func.count(func.distinct(SegmentEffort.user_id)))
        .where(col(SegmentEffort.segment_id).in_([s.id for s in near]), SegmentEffort.start_time < start,
               SegmentEffort.start_time >= start - timedelta(days=POPULAR_DAYS))
        .group_by(SegmentEffort.segment_id)
    ).all())  # fmt: skip

    def score(s: Segment) -> tuple[int, str]:
        # Desempate estable dentro de la semana y distinto entre semanas.
        return (counts.get(s.id, 0), hashlib.sha256(f"{monday}:{s.id}".encode()).hexdigest())

    ranked = sorted(near, key=score, reverse=True)
    if exclude is not None and len(ranked) > 1:
        ranked = [s for s in ranked if s.id != exclude]
    return ranked[0]


def week_segment(session: Session, user_id: int, today: date | None = None) -> Segment | None:
    """El tramo de la semana de la persona (sin repetir el de la semana pasada si hay alternativa)."""
    monday = monday_of(today or social.today_local())
    previous = _pick(session, user_id, monday - timedelta(days=7))
    return _pick(session, user_id, monday, exclude=previous.id if previous else None)


def week_card(session: Session, user_id: int, today: date | None = None) -> dict | None:
    """Para la tarjeta de Hoy: el tramo, tu mejor tiempo de siempre y de la semana, y la clasificación semanal."""
    today = today or social.today_local()
    seg = week_segment(session, user_id, today)
    if seg is None:
        return None
    monday = monday_of(today)
    now = datetime.now(UTC)
    board = seg_svc.leaderboard(session, user_id, seg.id, "all", "week", now)
    item = seg_svc._list_out(session, user_id, [seg])[0]
    return {
        "segment": item,
        "week_start": monday.isoformat(),
        "week_end": (monday + timedelta(days=6)).isoformat(),
        "days_left": (monday + timedelta(days=6) - today).days,
        "my_best_s": item["my_best_s"],
        "my_week_s": board["me"]["elapsed_s"] if board["me"] else None,
        "week_rank": board["me"]["rank"] if board["me"] else None,
        "week_total": board["total"],
        "week_best_s": board["best_s"],
        "top": board["top"][:5],
    }


def close_week(session: Session, today: date | None = None) -> int:
    """Domingo por la tarde: resumen a cada persona que ha recorrido su tramo de la semana."""
    today = today or social.today_local()
    sent = 0
    since = datetime.now(UTC) - timedelta(days=RECENT_DAYS)
    users = session.exec(
        select(SocialProfile.user_id).where(
            col(SocialProfile.user_id).in_(select(Activity.user_id).where(Activity.start_time >= since).distinct())
        )
    ).all()
    for uid in users:
        try:
            card = week_card(session, uid, today)
        except Exception:  # noqa: BLE001 - una persona no debe parar el resto
            session.rollback()
            logger.warning("No se pudo cerrar el tramo de la semana de una persona")
            continue
        if not card or card["week_rank"] is None:
            continue
        seg = card["segment"]
        social._notify(
            session, uid, f"wseg:{card['week_start']}:{uid}", "Tramo de la semana",
            f"«{seg['name']}»: {card['week_rank']}º de {card['week_total']} esta semana, "
            f"con {seg_svc.fmt_time(card['my_week_s'])}.",
            f"/social/tramos/{seg['id']}",
        )  # fmt: skip
        sent += 1
    return sent


# ─── Logros ──────────────────────────────────────────────────────────────────


def _ach(key: str, title: str, description: str, day: date, activity_id: int | None) -> dict:
    return {"key": key, "kind": "segment", "title": title, "description": description, "achieved_on": day,
            "activity_id": activity_id}  # fmt: skip


def achievement_candidates(session: Session, user_id: int) -> list[dict]:
    """Logros de tramos conseguidos (el día y la actividad en que se lograron, si se sabe)."""
    efforts = session.exec(
        select(SegmentEffort).where(SegmentEffort.user_id == user_id).order_by(SegmentEffort.start_time)
    ).all()
    if not efforts:
        return []
    out = [_ach("seg_first", "Primer tramo", "Tu primera pasada por un tramo.", efforts[0].start_time.date(),
                efforts[0].activity_id)]  # fmt: skip
    best: dict[int, float] = {}
    prs = 0
    for e in efforts:
        old = best.get(e.segment_id)
        if old is not None and e.elapsed_s < old:
            prs += 1
            if prs == PR_GOAL:
                out.append(_ach("seg_pr_10", "10 récords en tramos", "Has mejorado tu tiempo en tramos 10 veces.",
                                e.start_time.date(), e.activity_id))  # fmt: skip
        best[e.segment_id] = min(old, e.elapsed_s) if old is not None else e.elapsed_s
    today = social.today_local()
    for sid, mine in best.items():
        public = seg_svc._public_board(session, sid)
        rank, total = seg_svc.overall_rank(public, user_id, mine)
        if total >= TOP10_MIN_PEOPLE and rank <= 10:
            out.append(_ach("seg_top10", "Top 10 en un tramo", f"Puesto {rank} de {total} en un tramo.", today, None))
            break
    legends = seg_svc.legend_counts(session, list(best), user_id)
    if any((seg_svc._legend_pick(rows) or (None,))[0] == user_id for rows in legends.values()):
        out.append(_ach("seg_legend", "Leyenda local", "Nadie ha pasado más que tú por un tramo en 90 días.", today,
                        None))  # fmt: skip
    return out
