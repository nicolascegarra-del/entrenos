"""
Retos de grupo cooperativos: una meta común entre amigos («entre todos, 500 km en diciembre»).

- Invita quien lo crea, a personas con las que se sigue mutuamente (como en los duelos).
- Cuenta lo de quien se une, entre las fechas del reto y solo de actividades no «Solo yo».
- Los participantes se ven con nombre entre ellos (se han unido al mismo reto).
- Avisos al 50 %, al 90 % y al conseguirlo (sin repetir); al conseguirlo, logro para cada participante.
"""

from datetime import UTC, date, datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from app.models import Achievement, GroupChallenge, GroupChallengeMember, SocialProfile
from app.services import social
from app.services.es_format import num
from app.services.social import SocialError

METRICS = ("km", "time", "elevation", "days")
UNITS = {"km": "km", "time": "h", "elevation": "m", "days": "días"}
MAX_MEMBERS = 20
MAX_DAYS = 92
MAX_ACTIVE_PER_USER = 5
MILESTONES = (50, 90)


def _members(session: Session, ch_id: int) -> list[GroupChallengeMember]:
    return list(session.exec(select(GroupChallengeMember).where(GroupChallengeMember.challenge_id == ch_id)).all())


def _mine(session: Session, me: int, ch_id: int) -> tuple[GroupChallenge, GroupChallengeMember]:
    ch = session.get(GroupChallenge, ch_id)
    member = session.exec(select(GroupChallengeMember).where(
        GroupChallengeMember.challenge_id == ch_id, GroupChallengeMember.user_id == me
    )).first() if ch else None  # fmt: skip
    if ch is None or member is None:
        raise SocialError(404, "NOT_FOUND", "Reto no encontrado.")
    return ch, member


def _values(session: Session, ch: GroupChallenge, user_ids: list[int]) -> dict[int, float]:
    """Aportación de cada persona en la unidad del reto (km, horas, metros o días)."""
    end = min(ch.end_date, social.today_local())
    if end < ch.start_date:
        return dict.fromkeys(user_ids, 0.0)
    raw = social._totals(session, user_ids, ch.metric, ch.sport, ch.start_date, end, None)
    return {u: (v or 0) / 3600 if ch.metric == "time" else float(v or 0) for u, v in raw.items()}


def _fmt(ch: GroupChallenge, value: float) -> str:
    digits = 1 if ch.metric in ("km", "time") else 0
    return f"{num(value, digits)} {UNITS[ch.metric]}"


def create(session: Session, me: int, data: dict) -> dict:
    """
    Crea el reto (te unes tú) e invita a tus amigos mutuos. Avisa a los invitados.

    Raises:
        SocialError: 400 `BAD_DATE`/`BAD_INVITE`/`BAD_NAME`, 409 `PROFILE_REQUIRED`, 429 `GROUP_LIMIT`.
    """
    profile = social.require_profile(session, me)
    start: date = data["start_date"]
    end: date = data["end_date"]
    today = social.today_local()
    if start < today - timedelta(days=31) or end < max(start, today) or (end - start).days > MAX_DAYS:
        raise SocialError(400, "BAD_DATE", f"Fechas no válidas: debe acabar hoy o después y durar ≤ {MAX_DAYS} días.")
    active = session.exec(select(GroupChallengeMember.id).join(
        GroupChallenge, GroupChallenge.id == GroupChallengeMember.challenge_id
    ).where(GroupChallengeMember.user_id == me, GroupChallengeMember.status == "joined",
            GroupChallenge.status == "active")).all()  # fmt: skip
    if len(active) >= MAX_ACTIVE_PER_USER:
        raise SocialError(429, "GROUP_LIMIT", f"Como mucho {MAX_ACTIVE_PER_USER} retos de grupo a la vez.")
    name = social.clean_text(data["name"], 80)
    if len(name) < 3:
        raise SocialError(400, "BAD_NAME", "Ponle un nombre de al menos 3 letras.")
    invitees = sorted(set(data["invitees"]) - {me})
    if not invitees or len(invitees) >= MAX_MEMBERS:
        raise SocialError(400, "BAD_INVITE", f"Invita de 1 a {MAX_MEMBERS - 1} amigos.")
    for uid in invitees:
        mutual = (social.follow_status(session, me, uid) == "accepted"
                  and social.follow_status(session, uid, me) == "accepted")  # fmt: skip
        if not mutual or social.is_blocked(session, me, uid):
            raise SocialError(400, "BAD_INVITE", "Solo puedes invitar a quien te sigue y sigues.")
    ch = GroupChallenge(creator_id=me, name=name, metric=data["metric"], sport=data.get("sport", "all"),
                        target=data["target"], start_date=start, end_date=end)  # fmt: skip
    session.add(ch)
    session.commit()
    session.refresh(ch)
    session.add(GroupChallengeMember(challenge_id=ch.id, user_id=me, status="joined"))
    for uid in invitees:
        session.add(GroupChallengeMember(challenge_id=ch.id, user_id=uid))
    session.commit()
    for uid in invitees:
        social._notify(session, uid, f"grp:{ch.id}:inv", "🤝 Reto de grupo",
                       f"{profile.display_name} te invita a «{ch.name}»: entre todos, {_fmt(ch, ch.target)} "
                       f"antes del {ch.end_date:%d/%m}.", f"/social/retos/grupo/{ch.id}")  # fmt: skip
    return detail(session, me, ch.id)


def respond(session: Session, me: int, ch_id: int, action: str) -> dict:
    """join / decline (invitado) o leave (participante que no lo creó). cancel: solo quien lo creó."""
    ch, member = _mine(session, me, ch_id)
    if ch.status != "active":
        raise SocialError(409, "GROUP_STATE", "Este reto ya ha terminado.")
    if action == "cancel":
        if ch.creator_id != me:
            raise SocialError(403, "NOT_OWNER", "Solo quien lo creó puede cancelarlo.")
        ch.status = "cancelled"
        session.add(ch)
    else:
        allowed = {"join": ("invited", "declined"), "decline": ("invited",), "leave": ("joined",)}[action]
        if member.status not in allowed or (action == "leave" and ch.creator_id == me):
            raise SocialError(409, "GROUP_STATE", "No puedes hacer eso en este reto.")
        member.status = {"join": "joined", "decline": "declined", "leave": "declined"}[action]
        member.updated_at = datetime.now(UTC)
        session.add(member)
    session.commit()
    if action == "join":
        p = social.get_profile(session, me)
        who = p.display_name if p else "Alguien"
        social._notify(session, ch.creator_id, f"grp:{ch.id}:join:{me}", f"Reto «{ch.name}»", f"{who} se ha unido.",
                       f"/social/retos/grupo/{ch.id}")  # fmt: skip
        check(session, ch)
    return detail(session, me, ch.id)


def check(session: Session, ch: GroupChallenge, today: date | None = None) -> None:
    """Avisos de progreso y cierre (conseguido, o fallido al pasar la fecha). Idempotente."""
    if ch.status != "active":
        return
    today = today or social.today_local()
    joined = [m.user_id for m in _members(session, ch.id) if m.status == "joined"]
    total = sum(_values(session, ch, joined).values())
    pct = total / ch.target * 100 if ch.target else 0
    url = f"/social/retos/grupo/{ch.id}"
    if pct >= 100:
        ch.status = "achieved"
        ch.achieved_at = datetime.now(UTC)
        session.add(ch)
        session.commit()
        for uid in joined:
            session.add(Achievement(user_id=uid, key=f"group:{ch.id}", kind="challenge",
                                    title=f"Reto de grupo: {ch.name}"[:160],
                                    description=f"Entre todos, {_fmt(ch, total)}.", achieved_on=today))  # fmt: skip
            try:
                session.commit()
            except IntegrityError:
                session.rollback()
            social._notify(session, uid, f"grp:{ch.id}:done", "🎉 ¡Reto de grupo conseguido!",
                           f"«{ch.name}»: entre todos, {_fmt(ch, total)}.", url)  # fmt: skip
        return
    if ch.end_date < today:
        ch.status = "failed"
        session.add(ch)
        session.commit()
        for uid in joined:
            social._notify(session, uid, f"grp:{ch.id}:end", f"Reto «{ch.name}» terminado",
                           f"Os habéis quedado en el {round(pct)} %: {_fmt(ch, total)} de {_fmt(ch, ch.target)}.",
                           url)  # fmt: skip
        return
    reached = [m for m in MILESTONES if pct >= m]
    if reached:
        last = reached[-1]  # solo el último hito alcanzado (no avisar del 50 % si ya vais por el 90 %)
        for uid in joined:
            social._notify(session, uid, f"grp:{ch.id}:{last}", f"Reto «{ch.name}»: {last} %",
                           f"Lleváis {_fmt(ch, total)} de {_fmt(ch, ch.target)}.", url)  # fmt: skip


def check_user(session: Session, user_id: int) -> None:
    """Tras sincronizar: revisa los retos activos en los que participa la persona."""
    for ch in session.exec(select(GroupChallenge).join(
        GroupChallengeMember, GroupChallengeMember.challenge_id == GroupChallenge.id
    ).where(GroupChallengeMember.user_id == user_id, GroupChallengeMember.status == "joined",
            GroupChallenge.status == "active")).all():  # fmt: skip
        check(session, ch)


def close_all(session: Session, today: date | None = None) -> int:
    """Cada hora: cierra los vencidos (y da por conseguidos los que llegaron a la meta)."""
    n = 0
    for ch in session.exec(select(GroupChallenge).where(GroupChallenge.status == "active")).all():
        check(session, ch, today)
        n += ch.status != "active"
    return n


def _out(session: Session, me: int, ch: GroupChallenge, full: bool = False) -> dict:
    members = _members(session, ch.id)
    joined = [m.user_id for m in members if m.status == "joined"]
    values = _values(session, ch, joined)
    total = sum(values.values())
    mine = next((m for m in members if m.user_id == me), None)
    out = {
        "id": ch.id,
        "name": ch.name,
        "metric": ch.metric,
        "sport": ch.sport,
        "target": ch.target,
        "total": round(total, 1),
        "pct": min(100, round(total / ch.target * 100)) if ch.target else 0,
        "start_date": ch.start_date.isoformat(),
        "end_date": ch.end_date.isoformat(),
        "days_left": (ch.end_date - social.today_local()).days,
        "status": ch.status,
        "my_status": mine.status if mine else None,
        "is_creator": ch.creator_id == me,
        "members": len(joined),
    }
    if full:
        ids = {m.user_id for m in members}
        found = session.exec(select(SocialProfile).where(col(SocialProfile.user_id).in_(ids))).all()
        profiles = {p.user_id: p for p in found}
        rows = []
        for m in members:
            if m.status == "declined":
                continue
            p = profiles.get(m.user_id)
            rows.append({"user_id": m.user_id, "display_name": p.display_name if p else "Alguien",
                         "handle": p.handle if p else "", "status": m.status,
                         "value": round(values.get(m.user_id, 0), 1), "is_me": m.user_id == me})  # fmt: skip
        out["contributions"] = sorted(rows, key=lambda r: (r["status"] != "joined", -r["value"]))
    return out


def detail(session: Session, me: int, ch_id: int) -> dict:
    ch, _ = _mine(session, me, ch_id)
    return _out(session, me, ch, full=True)


def list_for(session: Session, me: int) -> dict:
    rows = session.exec(select(GroupChallenge, GroupChallengeMember).join(
        GroupChallengeMember, GroupChallengeMember.challenge_id == GroupChallenge.id
    ).where(GroupChallengeMember.user_id == me, GroupChallengeMember.status != "declined")
     .order_by(GroupChallenge.end_date.desc()).limit(40)).all()  # type: ignore[attr-defined]  # fmt: skip
    out: dict[str, list[dict]] = {"invited": [], "active": [], "finished": []}
    for ch, m in rows:
        item = _out(session, me, ch)
        if ch.status != "active":
            out["finished"].append(item)
        elif m.status == "invited":
            out["invited"].append(item)
        else:
            out["active"].append(item)
    return out
