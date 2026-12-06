"""
Quedadas: entrenos en grupo con fecha, punto de encuentro y, si se quiere, recorrido.

Privacidad:
- El punto de encuentro se guarda redondeado (~100 m): es un sitio público para quedar, no una casa.
- `followers`: la ven quienes siguen al organizador (aceptado, sin bloqueo). `invited`: solo los invitados.
- De los asistentes, cada persona ve con nombre al organizador, a quien sigue y a sí misma; el resto cuenta
  como «y N más».

Al sincronizar, la actividad de un asistente (va o quizá) que empieza entre 1 h antes y 2 h después de la
hora y a menos de 1 km del punto se enlaza sola a la quedada («entrenasteis juntos»).
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, func, or_
from sqlmodel import Session, col, select

from app.models import Activity, Follow, Meetup, MeetupAttendee, PlannedRoute, Segment, SocialProfile
from app.services import segments as seg_svc
from app.services import social
from app.services.route_planner import to_gpx
from app.services.routes import haversine
from app.services.social import SocialError

RSVP = ("going", "maybe", "no")
LINK_RADIUS_M = 1000
LINK_BEFORE = timedelta(hours=1)
LINK_AFTER = timedelta(hours=2)
REMIND_BEFORE = timedelta(hours=3)
MAX_INVITES = 50
MAX_UPCOMING_PER_USER = 10
HISTORY_DAYS = 30


def _followers(me: int) -> object:
    return select(Follow.follower_id).where(Follow.followee_id == me, Follow.status == "accepted")


def _can_see(session: Session, me: int, m: Meetup, attendee: MeetupAttendee | None) -> bool:
    if me == m.organizer_id or attendee is not None:
        return True
    if m.visibility != "followers" or social.is_blocked(session, me, m.organizer_id):
        return False
    return social.follow_status(session, me, m.organizer_id) == "accepted"


def _attendee(session: Session, meetup_id: int, user_id: int) -> MeetupAttendee | None:
    return session.exec(select(MeetupAttendee).where(
        MeetupAttendee.meetup_id == meetup_id, MeetupAttendee.user_id == user_id
    )).first()  # fmt: skip


def _visible(session: Session, me: int, meetup_id: int) -> tuple[Meetup, MeetupAttendee | None]:
    m = session.get(Meetup, meetup_id)
    att = _attendee(session, meetup_id, me) if m else None
    if m is None or not _can_see(session, me, m, att):
        raise SocialError(404, "NOT_FOUND", "Quedada no encontrada.")
    return m, att


# ─── Crear ───────────────────────────────────────────────────────────────────


def _course(
    session: Session, me: int, route_id: int | None, segment_id: int | None
) -> tuple[list | None, float | None]:
    if route_id is not None:
        route = session.get(PlannedRoute, route_id)
        if route is None or route.user_id != me:
            raise SocialError(404, "NOT_FOUND", "Ruta no encontrada.")
        tr = seg_svc.route_track(route)
        if len(tr.pts) < 2:
            raise SocialError(400, "NO_GPS", "La ruta no tiene trazado.")
        return seg_svc.resample(tr, 0, tr.cum[-1], min(seg_svc.POLY_MAX, max(2, int(tr.cum[-1] // 25) + 1))), round(
            tr.cum[-1], 1
        )
    if segment_id is not None:
        seg = session.get(Segment, segment_id)
        if seg is None or seg.status != "active":
            raise SocialError(404, "NOT_FOUND", "Tramo no encontrado.")
        return seg.polyline, seg.distance_m
    return None, None


def create(session: Session, me: int, data: dict) -> dict:
    """
    Crea una quedada e invita (si hay) a personas que te siguen. Avisa a los invitados.

    Raises:
        SocialError: 409 `PROFILE_REQUIRED`, 400 `BAD_DATE`/`BAD_INVITE`, 404 ruta o tramo, 429 `MEETUP_LIMIT`.
    """
    profile = social.require_profile(session, me)
    starts_at: datetime = data["starts_at"]
    if starts_at.tzinfo is None:
        starts_at = starts_at.replace(tzinfo=social.TZ)
    now = datetime.now(UTC)
    if starts_at < now or starts_at > now + timedelta(days=180):
        raise SocialError(400, "BAD_DATE", "La quedada debe ser en los próximos 6 meses.")
    upcoming = session.exec(select(func.count()).select_from(Meetup).where(
        Meetup.organizer_id == me, Meetup.status == "scheduled", Meetup.starts_at >= now
    )).one()  # fmt: skip
    if upcoming >= MAX_UPCOMING_PER_USER:
        raise SocialError(429, "MEETUP_LIMIT", f"Como mucho {MAX_UPCOMING_PER_USER} quedadas próximas a la vez.")
    title = social.clean_text(data["title"], 120)
    if len(title) < 3:
        raise SocialError(400, "BAD_NAME", "Ponle un título de al menos 3 letras.")
    invitees = sorted(set(data.get("invitees") or []) - {me})[:MAX_INVITES]
    if invitees:
        allowed = set(session.exec(_followers(me)).all())
        if not set(invitees) <= allowed or any(social.is_blocked(session, me, u) for u in invitees):
            raise SocialError(400, "BAD_INVITE", "Solo puedes invitar a personas que te siguen.")
    geometry, distance = _course(session, me, data.get("route_id"), data.get("segment_id"))
    m = Meetup(
        organizer_id=me, title=title, sport=data["sport"], starts_at=starts_at.astimezone(UTC),
        meet_lat=round(data["meet_lat"], 3), meet_lon=round(data["meet_lon"], 3),
        place=social.clean_text(data.get("place"), 120), geometry=geometry, distance_m=distance,
        pace=social.clean_text(data.get("pace"), 40), capacity=data.get("capacity"),
        visibility=data.get("visibility", "followers"), notes=social.clean_text(data.get("notes"), 500, True),
    )  # fmt: skip
    session.add(m)
    session.commit()
    session.refresh(m)
    session.add(MeetupAttendee(meetup_id=m.id, user_id=me, status="going"))
    for uid in invitees:
        session.add(MeetupAttendee(meetup_id=m.id, user_id=uid, status="invited"))
    session.commit()
    when = m.starts_at.astimezone(social.TZ)
    for uid in invitees:
        social._notify(session, uid, f"meet:{m.id}:inv", "📍 Te invitan a una quedada",
                       f"{profile.display_name}: «{m.title}» el {when:%d/%m} a las {when:%H:%M}.",
                       f"/social/quedadas/{m.id}")  # fmt: skip
    return detail(session, me, m.id)


# ─── Responder y cancelar ────────────────────────────────────────────────────


def rsvp(session: Session, me: int, meetup_id: int, status: str) -> dict:
    """Voy, quizá o no voy. Avisa al organizador cuando alguien se apunta."""
    m, att = _visible(session, me, meetup_id)
    if m.status != "scheduled" or m.starts_at < datetime.now(UTC) - LINK_AFTER:
        raise SocialError(409, "MEETUP_CLOSED", "Esta quedada ya no admite cambios.")
    if me == m.organizer_id:
        raise SocialError(409, "MEETUP_ORGANIZER", "Organizas tú: si no puedes ir, cancélala.")
    social.require_profile(session, me)
    if status == "going" and m.capacity and (att is None or att.status != "going"):
        going = session.exec(select(func.count()).select_from(MeetupAttendee).where(
            MeetupAttendee.meetup_id == m.id, MeetupAttendee.status == "going"
        )).one()  # fmt: skip
        if going >= m.capacity:
            raise SocialError(409, "MEETUP_FULL", "No quedan plazas.")
    if att is None:
        att = MeetupAttendee(meetup_id=m.id, user_id=me)
    was = att.status
    att.status = status
    att.updated_at = datetime.now(UTC)
    session.add(att)
    session.commit()
    if status == "going" and was != "going":
        p = social.get_profile(session, me)
        social._notify(session, m.organizer_id, f"meet:{m.id}:going:{me}", f"Quedada «{m.title}»",
                       f"{p.display_name if p else 'Alguien'} se apunta.", f"/social/quedadas/{m.id}")  # fmt: skip
    return detail(session, me, m.id)


def cancel(session: Session, me: int, meetup_id: int) -> dict:
    m, _ = _visible(session, me, meetup_id)
    if m.organizer_id != me:
        raise SocialError(403, "NOT_OWNER", "Solo quien organiza puede cancelarla.")
    if m.status != "scheduled":
        raise SocialError(409, "MEETUP_CLOSED", "Ya estaba cancelada.")
    m.status = "cancelled"
    session.add(m)
    session.commit()
    for uid in session.exec(select(MeetupAttendee.user_id).where(
        MeetupAttendee.meetup_id == m.id, col(MeetupAttendee.status).in_(("going", "maybe", "invited")),
        MeetupAttendee.user_id != me,
    )).all():  # fmt: skip
        social._notify(session, uid, f"meet:{m.id}:cancel", "Quedada cancelada",
                       f"«{m.title}» se ha cancelado.", f"/social/quedadas/{m.id}")  # fmt: skip
    return detail(session, me, m.id)


# ─── Enlazar actividades y recordatorios ─────────────────────────────────────


def link_activity(session: Session, activity: Activity) -> int | None:
    """Enlaza una actividad nueva a la quedada a la que iba su dueño (por hora y lugar). Devuelve su id."""
    family = seg_svc.eligible_family(activity)
    if family is None:
        return None
    rows = session.exec(
        select(Meetup, MeetupAttendee)
        .join(MeetupAttendee, MeetupAttendee.meetup_id == Meetup.id)
        .where(MeetupAttendee.user_id == activity.user_id, col(MeetupAttendee.status).in_(("going", "maybe")),
               col(MeetupAttendee.activity_id).is_(None), Meetup.status == "scheduled", Meetup.sport == family,
               Meetup.starts_at >= activity.start_time - LINK_AFTER,
               Meetup.starts_at <= activity.start_time + LINK_BEFORE)
    ).all()  # fmt: skip
    if not rows:
        return None
    tr = seg_svc.load_track(session, activity.id)
    if not tr.pts:
        return None
    start = tr.pts[0]
    for m, att in rows:
        if haversine((start[0], start[1]), (m.meet_lat, m.meet_lon)) <= LINK_RADIUS_M:
            att.activity_id = activity.id
            att.status = "going"
            session.add(att)
            session.commit()
            return m.id
    return None


def remind(session: Session, now: datetime | None = None) -> int:
    """Cada hora: recuerda la quedada a quien va o quizá va, unas 3 h antes."""
    now = now or datetime.now(UTC)
    sent = 0
    for m in session.exec(select(Meetup).where(
        Meetup.status == "scheduled", Meetup.starts_at > now, Meetup.starts_at <= now + REMIND_BEFORE
    )).all():  # fmt: skip
        when = m.starts_at.astimezone(social.TZ)
        for uid in session.exec(select(MeetupAttendee.user_id).where(
            MeetupAttendee.meetup_id == m.id, col(MeetupAttendee.status).in_(("going", "maybe"))
        )).all():  # fmt: skip
            if social._notify(session, uid, f"meet:{m.id}:remind", f"Hoy: «{m.title}»",
                              f"A las {when:%H:%M}{' en ' + m.place if m.place else ''}.",
                              f"/social/quedadas/{m.id}"):  # fmt: skip
                sent += 1
    return sent


# ─── Salida ──────────────────────────────────────────────────────────────────


def _out(session: Session, me: int, m: Meetup, full: bool = False) -> dict:
    atts = session.exec(select(MeetupAttendee).where(MeetupAttendee.meetup_id == m.id)).all()
    ids = {a.user_id for a in atts} | {m.organizer_id}
    profiles = {p.user_id: p for p in session.exec(select(SocialProfile).where(col(SocialProfile.user_id).in_(ids)))}
    friends = set(session.exec(social._followees(me)).all()) if full else set()
    mine = next((a for a in atts if a.user_id == me), None)
    counts = {s: sum(1 for a in atts if a.status == s) for s in ("going", "maybe")}
    org = profiles.get(m.organizer_id)
    out = {
        "id": m.id,
        "title": m.title,
        "sport": m.sport,
        "starts_at": m.starts_at.isoformat(),
        "place": m.place,
        "distance_m": round(m.distance_m) if m.distance_m else None,
        "pace": m.pace,
        "capacity": m.capacity,
        "visibility": m.visibility,
        "status": "past" if m.status == "scheduled" and m.starts_at < datetime.now(UTC) - LINK_AFTER else m.status,
        "organizer": {
            "user_id": m.organizer_id,
            "display_name": org.display_name if org else "Alguien",
            "handle": org.handle if org else "",
        },  # fmt: skip
        "is_organizer": me == m.organizer_id,
        "my_status": mine.status if mine else None,
        "going": counts["going"],
        "maybe": counts["maybe"],
    }
    if full:
        shown, hidden = [], 0
        for a in sorted(atts, key=lambda a: (a.user_id != m.organizer_id, a.status != "going", a.updated_at)):
            if a.status not in ("going", "maybe"):
                continue
            p = profiles.get(a.user_id)
            if p and (a.user_id in (me, m.organizer_id) or a.user_id in friends):
                shown.append({"user_id": a.user_id, "display_name": p.display_name, "handle": p.handle,
                              "status": a.status, "trained": a.activity_id is not None})  # fmt: skip
            else:
                hidden += 1
        out |= {
            "meet_lat": m.meet_lat,
            "meet_lon": m.meet_lon,
            "geometry": [p[:2] for p in m.geometry] if m.geometry else None,
            "notes": m.notes,
            "attendees": shown,
            "others": hidden,
            "trained_together": sum(1 for a in atts if a.activity_id is not None),
            "my_activity_id": mine.activity_id if mine else None,
        }
    return out


def detail(session: Session, me: int, meetup_id: int) -> dict:
    m, _ = _visible(session, me, meetup_id)
    return _out(session, me, m, full=True)


def list_for(session: Session, me: int) -> dict:
    """Próximas (mías, invitado o de quien sigo) y las de los últimos 30 días."""
    now = datetime.now(UTC)
    mine_ids = select(MeetupAttendee.meetup_id).where(MeetupAttendee.user_id == me)
    rows = session.exec(
        select(Meetup)
        .where(
            Meetup.starts_at >= now - timedelta(days=HISTORY_DAYS),
            or_(Meetup.organizer_id == me, col(Meetup.id).in_(mine_ids),
                and_(Meetup.visibility == "followers", col(Meetup.organizer_id).in_(social._followees(me)),
                     social._not_blocked(Meetup.organizer_id, me))),
        )
        .order_by(Meetup.starts_at)
        .limit(100)
    ).all()  # fmt: skip
    upcoming, past = [], []
    for m in rows:
        item = _out(session, me, m)
        (past if item["status"] in ("past", "cancelled") and m.starts_at < now else upcoming).append(item)
    return {"upcoming": upcoming, "past": list(reversed(past))}


def gpx(session: Session, me: int, meetup_id: int) -> tuple[str, bytes]:
    m, _ = _visible(session, me, meetup_id)
    if not m.geometry:
        raise SocialError(404, "NOT_FOUND", "Esta quedada no tiene recorrido.")
    return m.title, to_gpx(m.title, [[p[0], p[1], p[2] if len(p) > 2 else None] for p in m.geometry])


def activity_meetups(session: Session, activity_ids: list[int]) -> dict[int, dict]:
    """Para el feed: quedada enlazada a cada actividad y cuántas personas entrenaron juntas."""
    if not activity_ids:
        return {}
    rows = session.exec(
        select(MeetupAttendee.activity_id, Meetup.id, Meetup.title)
        .join(Meetup, Meetup.id == MeetupAttendee.meetup_id)
        .where(col(MeetupAttendee.activity_id).in_(activity_ids))
    ).all()
    if not rows:
        return {}
    together = dict(session.exec(
        select(MeetupAttendee.meetup_id, func.count())
        .where(col(MeetupAttendee.meetup_id).in_({r[1] for r in rows}), col(MeetupAttendee.activity_id).is_not(None))
        .group_by(MeetupAttendee.meetup_id)
    ).all())  # fmt: skip
    return {aid: {"id": mid, "title": title, "people": together.get(mid, 1)} for aid, mid, title in rows}
