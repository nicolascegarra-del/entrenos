"""
Retos con recorrido entre amigos: mandar una ruta, el recorrido de un entreno o un tramo como reto.

Modos:
- `beat_time`: hay un tiempo que batir (el del retador en ese recorrido). Si el retado lo baja antes del
  plazo, gana al momento; si no, al acabar el plazo gana el retador.
- `fastest`: ruta sin tiempo (o tramo sin pasada propia): al acabar el plazo gana el más rápido de los dos.

El recorrido se congela al crear el reto. Desde una actividad se quitan los extremos ocultos del mapa
(`hide_map_ends_m`), para no enseñar dónde vive nadie. Las pasadas se detectan como las de un tramo
(`segments.find_efforts`) y solo cuentan actividades posteriores a la aceptación y hasta el último día.
"""

import logging
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from typing import Any

from sqlalchemy import and_, or_
from sqlmodel import Session, col, select

from app.models import Activity, PlannedRoute, RouteChallenge, Segment, SegmentEffort, SocialProfile
from app.services import segments as seg_svc
from app.services import social
from app.services.plan_steps import local_day
from app.services.route_planner import to_gpx
from app.services.social import SocialError, today_local

logger = logging.getLogger(__name__)

MIN_LEN_M = 500
MAX_LEN_M = 100_000
MAX_DAYS = 60
MAX_OPEN_PER_PAIR = 3
GHOST_STEP_M = 50
OPEN = ("pending", "active")
SOURCES = ("activity", "route", "segment")
ROUTE_MODE = {"running": "asfalto", "cycling": "bici"}


def _course(ch: RouteChallenge) -> Any:
    """El reto visto como un tramo (polilínea, distancia y deporte) para reutilizar la detección."""
    return SimpleNamespace(polyline=ch.geometry, distance_m=ch.distance_m, sport=ch.sport)


def _poly(tr: seg_svc.Track, start_m: float, end_m: float) -> list[list[float | None]]:
    length = end_m - start_m
    return seg_svc.resample(tr, start_m, end_m, max(2, min(seg_svc.POLY_MAX, int(length // 25) + 1)))


def _check_length(length: float) -> None:
    if length < MIN_LEN_M or length > MAX_LEN_M:
        raise SocialError(400, "BAD_LENGTH", f"El recorrido debe medir entre {MIN_LEN_M} m y {MAX_LEN_M // 1000} km.")


# ─── Origen del recorrido ────────────────────────────────────────────────────


def _from_activity(session: Session, me: int, activity_id: int) -> dict:
    activity = session.get(Activity, activity_id)
    if activity is None or activity.user_id != me:
        raise SocialError(404, "NOT_FOUND", "Actividad no encontrada.")
    family = seg_svc.eligible_family(activity)
    if family is None:
        raise SocialError(400, "NO_GPS", "Esta actividad no sirve para un reto (sin GPS, manual o en interior).")
    tr = seg_svc.load_track(session, activity.id)
    profile = social.get_profile(session, me)
    hide = profile.hide_map_ends_m if profile else 300
    if len(tr.pts) < 2:
        raise SocialError(400, "NO_GPS", "Esta actividad no tiene trazado GPS.")
    start_m, end_m = float(hide), tr.cum[-1] - hide
    _check_length(end_m - start_m)
    poly = _poly(tr, start_m, end_m)
    course = SimpleNamespace(polyline=poly, distance_m=end_m - start_m, sport=family)
    found = seg_svc.find_efforts(tr, course)
    if not found:
        raise SocialError(400, "NO_TIME", "No se pudo medir tu tiempo en este recorrido.")
    i, j, elapsed = found[0]
    return {
        "name": activity.name or "Recorrido",
        "sport": family,
        "geometry": poly,
        "distance_m": round(end_m - start_m, 1),
        "mode": "beat_time",
        "target_s": round(elapsed, 1),
        "ref": [activity.id, tr.idx[i], tr.idx[j]],
    }


def _from_route(session: Session, me: int, route_id: int) -> dict:
    route = session.get(PlannedRoute, route_id)
    if route is None or route.user_id != me:
        raise SocialError(404, "NOT_FOUND", "Ruta no encontrada.")
    tr = seg_svc.route_track(route)
    if len(tr.pts) < 2:
        raise SocialError(400, "NO_GPS", "La ruta no tiene trazado.")
    _check_length(tr.cum[-1])
    return {
        "name": route.name,
        "sport": seg_svc.ROUTE_MODES.get(route.mode, "running"),
        "geometry": _poly(tr, 0, tr.cum[-1]),
        "distance_m": round(tr.cum[-1], 1),
        "mode": "fastest",
        "target_s": None,
        "ref": None,
    }


def _from_segment(session: Session, me: int, segment_id: int) -> dict:
    seg = session.get(Segment, segment_id)
    if seg is None or seg.status != "active":
        raise SocialError(404, "NOT_FOUND", "Tramo no encontrado.")
    best = session.exec(select(SegmentEffort).where(
        SegmentEffort.segment_id == seg.id, SegmentEffort.user_id == me
    ).order_by(SegmentEffort.elapsed_s).limit(1)).first()  # fmt: skip
    return {
        "name": seg.name,
        "sport": seg.sport,
        "geometry": seg.polyline,
        "distance_m": seg.distance_m,
        "mode": "beat_time" if best else "fastest",
        "target_s": best.elapsed_s if best else None,
        "ref": [best.activity_id, best.start_idx, best.end_idx] if best else None,
    }


# ─── Crear y responder ───────────────────────────────────────────────────────


def _check_pair(session: Session, me: int, opponent_id: int) -> tuple[SocialProfile, SocialProfile]:
    """Mismo criterio que los duelos: seguirse mutuamente (aceptado) o perfil público, sin bloqueo."""
    mine = social.require_profile(session, me)
    target = social._target_profile(session, me, opponent_id)
    mutual = (social.follow_status(session, me, opponent_id) == "accepted"
              and social.follow_status(session, opponent_id, me) == "accepted")  # fmt: skip
    if not mutual and target.visibility != "public":
        raise SocialError(403, "NOT_FRIENDS", "Solo puedes retar a quien te sigue y sigues, o a un perfil público.")
    return mine, target


def _pair_clause(a: int, b: int) -> Any:
    return or_(
        and_(RouteChallenge.challenger_id == a, RouteChallenge.opponent_id == b),
        and_(RouteChallenge.challenger_id == b, RouteChallenge.opponent_id == a),
    )


def _goal_text(ch: RouteChallenge) -> str:
    if ch.mode == "beat_time":
        return f"bate {seg_svc.fmt_time(ch.target_s)}"
    return "el más rápido gana"


def create(session: Session, me: int, opponent_id: int, source: str, source_id: int, days: int) -> dict:
    """
    Crea un reto con recorrido. Avisa a la otra persona.

    Raises:
        SocialError: 403 `NOT_FRIENDS`, 404, 400 (`BAD_LENGTH`, `NO_GPS`…), 409 `CHALLENGE_LIMIT`.
    """
    my_profile, _ = _check_pair(session, me, opponent_id)
    open_count = len(session.exec(select(RouteChallenge.id).where(
        _pair_clause(me, opponent_id), col(RouteChallenge.status).in_(OPEN)
    )).all())  # fmt: skip
    if open_count >= MAX_OPEN_PER_PAIR:
        raise SocialError(
            409, "CHALLENGE_LIMIT", f"Como mucho {MAX_OPEN_PER_PAIR} retos abiertos con la misma persona."
        )
    data = {"activity": _from_activity, "route": _from_route, "segment": _from_segment}[source](session, me, source_id)
    ch = RouteChallenge(
        challenger_id=me, opponent_id=opponent_id, source=source, source_id=source_id, name=data["name"][:120],
        sport=data["sport"], geometry=data["geometry"], distance_m=data["distance_m"], mode=data["mode"],
        target_s=data["target_s"], challenger_best_s=data["target_s"], challenger_ref=data["ref"],
        deadline=today_local() + timedelta(days=max(1, min(MAX_DAYS, days))),
    )  # fmt: skip
    session.add(ch)
    session.commit()
    session.refresh(ch)
    social._notify(
        session,
        opponent_id,
        f"rch:{ch.id}:new",
        "🏁 Te han retado en un recorrido",
        f"{my_profile.display_name}: «{ch.name}» ({seg_svc.num(ch.distance_m / 1000, 1)} km), {_goal_text(ch)} "
        f"antes del {ch.deadline:%d/%m}.",
        f"/social/retos/{ch.id}",
    )
    return detail(session, me, ch.id)


def _mine(session: Session, me: int, challenge_id: int) -> RouteChallenge:
    ch = session.get(RouteChallenge, challenge_id)
    if ch is None or me not in (ch.challenger_id, ch.opponent_id):
        raise SocialError(404, "NOT_FOUND", "Reto no encontrado.")
    return ch


def action(session: Session, me: int, challenge_id: int, what: str) -> dict:
    """accept / decline (el retado, si está pendiente) o cancel (el retador, si está pendiente)."""
    ch = _mine(session, me, challenge_id)
    allowed = {"accept": ch.opponent_id, "decline": ch.opponent_id, "cancel": ch.challenger_id}
    if ch.status != "pending" or allowed.get(what) != me:
        raise SocialError(409, "CHALLENGE_STATE", "Este reto ya no admite ese cambio.")
    ch.status = {"accept": "active", "decline": "declined", "cancel": "cancelled"}[what]
    if what == "accept":
        ch.accepted_at = datetime.now(UTC)
        if ch.mode == "fastest":
            ch.challenger_best_s = ch.challenger_ref = None  # en «el más rápido» solo vale desde hoy
    session.add(ch)
    session.commit()
    if what in ("accept", "decline"):
        other = social.get_profile(session, me)
        name = other.display_name if other else "Tu amigo"
        verb = "ha aceptado" if what == "accept" else "ha rechazado"
        social._notify(session, ch.challenger_id, f"rch:{ch.id}:{what}", f"Reto «{ch.name}»",
                       f"{name} {verb} tu reto.", f"/social/retos/{ch.id}")  # fmt: skip
    return detail(session, me, ch.id)


# ─── Resolución ──────────────────────────────────────────────────────────────


def _finish(session: Session, ch: RouteChallenge, winner_id: int | None) -> None:
    ch.status = "finished"
    ch.winner_id = winner_id
    ch.finished_at = datetime.now(UTC)
    session.add(ch)
    session.commit()
    names = {p.user_id: p.display_name for p in session.exec(select(SocialProfile).where(
        col(SocialProfile.user_id).in_([ch.challenger_id, ch.opponent_id])
    )).all()}  # fmt: skip
    for uid in (ch.challenger_id, ch.opponent_id):
        if winner_id is None:
            body = f"Reto «{ch.name}» terminado sin ganador: nadie lo completó."
        elif winner_id == uid:
            body = f"🏆 ¡Has ganado el reto «{ch.name}»!"
        else:
            body = f"{names.get(winner_id, 'Tu rival')} ha ganado el reto «{ch.name}». ¿Revancha?"
        social._notify(session, uid, f"rch:{ch.id}:end", "Reto terminado", body, f"/social/retos/{ch.id}")


def _counts(ch: RouteChallenge, activity: Activity) -> bool:
    if ch.accepted_at is None or activity.start_time < ch.accepted_at:
        return False
    return local_day(activity.start_time, activity.timezone) <= ch.deadline


def match_activity(session: Session, activity: Activity) -> int:
    """Pasadas de una actividad nueva por los retos activos de su dueño. Devuelve cuántas mejoraron una marca."""
    family = seg_svc.eligible_family(activity)
    if family is None:
        return 0
    uid = activity.user_id
    challenges = session.exec(select(RouteChallenge).where(
        RouteChallenge.status == "active", RouteChallenge.sport == family,
        or_(RouteChallenge.opponent_id == uid,
            and_(RouteChallenge.challenger_id == uid, RouteChallenge.mode == "fastest")),
    )).all()  # fmt: skip
    challenges = [c for c in challenges if _counts(c, activity)]
    if not challenges:
        return 0
    tr = seg_svc.load_track(session, activity.id)
    improved = 0
    for ch in challenges:
        found = seg_svc.find_efforts(tr, _course(ch))
        if not found:
            continue
        i, j, elapsed = min(found, key=lambda f: f[2] or float("inf"))
        side = "opponent" if uid == ch.opponent_id else "challenger"
        best = getattr(ch, f"{side}_best_s")
        if best is not None and elapsed >= best:
            continue
        setattr(ch, f"{side}_best_s", round(elapsed, 1))
        setattr(ch, f"{side}_ref", [activity.id, tr.idx[i], tr.idx[j]])
        session.add(ch)
        session.commit()
        improved += 1
        other = ch.challenger_id if uid == ch.opponent_id else ch.opponent_id
        me = social.get_profile(session, uid)
        name = me.display_name if me else "Tu rival"
        if ch.mode == "beat_time" and ch.target_s is not None and elapsed < ch.target_s:
            social._notify(session, other, f"rch:{ch.id}:beaten", f"{name} ha batido tu tiempo",
                           f"«{ch.name}»: {seg_svc.fmt_time(elapsed)}, {seg_svc.fmt_time(ch.target_s - elapsed)} "
                           "menos que el tuyo.", f"/social/retos/{ch.id}")  # fmt: skip
            _finish(session, ch, uid)
        else:
            social._notify(session, other, f"rch:{ch.id}:time:{uid}:{round(elapsed)}", f"Reto «{ch.name}»",
                           f"{name} ha marcado {seg_svc.fmt_time(elapsed)}.", f"/social/retos/{ch.id}")  # fmt: skip
    return improved


def close_expired(session: Session, today: date | None = None) -> int:
    """
    Cada hora: cierra los retos vencidos (beat_time sin batir → gana el retador; fastest → el más rápido),
    caduca los pendientes y avisa 2 días antes del final.
    """
    today = today or today_local()
    closed = 0
    for ch in session.exec(select(RouteChallenge).where(
        col(RouteChallenge.status).in_(OPEN), RouteChallenge.deadline < today
    )).all():  # fmt: skip
        if ch.status == "pending":
            ch.status = "expired"
            session.add(ch)
            session.commit()
        elif ch.mode == "beat_time":
            _finish(session, ch, ch.challenger_id)
        else:
            times = {ch.challenger_id: ch.challenger_best_s, ch.opponent_id: ch.opponent_best_s}
            done = {u: t for u, t in times.items() if t is not None}
            winner = min(done, key=lambda u: done[u]) if done else None
            if len(done) == 2 and len(set(done.values())) == 1:
                winner = None  # empate exacto
            _finish(session, ch, winner)
        closed += 1
    for ch in session.exec(select(RouteChallenge).where(
        RouteChallenge.status == "active", RouteChallenge.deadline == today + timedelta(days=2)
    )).all():  # fmt: skip
        targets = [ch.opponent_id] if ch.mode == "beat_time" else [ch.challenger_id, ch.opponent_id]
        for uid in targets:
            social._notify(session, uid, f"rch:{ch.id}:reminder:{uid}", f"Reto «{ch.name}»",
                           f"Quedan 2 días: {_goal_text(ch)}.", f"/social/retos/{ch.id}")  # fmt: skip
    return closed


# ─── Fantasma ────────────────────────────────────────────────────────────────


def _effort_series(session: Session, ref: list) -> tuple[list[float], list[float]] | None:
    """Distancia y tiempo (desde el inicio de la pasada) de una pasada guardada como [actividad, ini, fin]."""
    activity_id, start_idx, end_idx = ref
    tr = seg_svc.load_track(session, activity_id)
    try:
        i, j = tr.idx.index(start_idx), tr.idx.index(end_idx)
    except ValueError:
        return None
    d0, t0 = tr.cum[i], tr.t[i]
    if t0 is None:
        return None
    dist, time = [], []
    for k in range(i, j + 1):
        if tr.t[k] is not None:
            dist.append(tr.cum[k] - d0)
            time.append(tr.t[k] - t0)
    return dist, time


def _splits(dist: list[float], time: list[float], until: float) -> list[float | None]:
    out = []
    for km in range(1, int(until // 1000) + 1):
        a = seg_svc._interp(dist, time, (km - 1) * 1000)
        b = seg_svc._interp(dist, time, km * 1000)
        out.append(round(b - a, 1) if a is not None and b is not None else None)
    return out


def ghost(session: Session, me: int, challenge_id: int) -> dict:
    """
    Las dos mejores pasadas alineadas por distancia: `gap_s` > 0 significa que el retado iba por detrás
    del retador en ese punto. Parciales por km de los dos.
    """
    ch = _mine(session, me, challenge_id)
    if not ch.challenger_ref or not ch.opponent_ref:
        return {"available": False, "points": [], "splits": [], "distance_m": round(ch.distance_m)}
    a = _effort_series(session, ch.challenger_ref)
    b = _effort_series(session, ch.opponent_ref)
    if not a or not b:
        return {"available": False, "points": [], "splits": [], "distance_m": round(ch.distance_m)}
    until = min(a[0][-1], b[0][-1])
    step = max(GHOST_STEP_M, until / 300)
    points, x = [], 0.0
    while x <= until:
        ta, tb = seg_svc._interp(a[0], a[1], x), seg_svc._interp(b[0], b[1], x)
        if ta is not None and tb is not None:
            points.append({"distance_m": round(x), "gap_s": round(tb - ta, 1)})
        x += step
    sa, sb = _splits(a[0], a[1], until), _splits(b[0], b[1], until)
    return {
        "available": True,
        "distance_m": round(until),
        "points": points,
        "splits": [
            {
                "km": k + 1,
                "challenger": x1,
                "opponent": x2,
                "diff": round(x2 - x1, 1) if x1 is not None and x2 is not None else None,
            }
            for k, (x1, x2) in enumerate(zip(sa, sb, strict=False))
        ],  # fmt: skip
    }


# ─── Listas, detalle, GPX, guardar como ruta y revancha ──────────────────────


def _profiles(session: Session, ids: set[int]) -> dict[int, SocialProfile]:
    return {p.user_id: p for p in session.exec(select(SocialProfile).where(col(SocialProfile.user_id).in_(ids))).all()}


def _out(ch: RouteChallenge, me: int, profiles: dict[int, SocialProfile], full: bool = False) -> dict:
    other_id = ch.opponent_id if me == ch.challenger_id else ch.challenger_id
    other = profiles.get(other_id)
    mine_best = ch.challenger_best_s if me == ch.challenger_id else ch.opponent_best_s
    their_best = ch.opponent_best_s if me == ch.challenger_id else ch.challenger_best_s
    out = {
        "id": ch.id,
        "name": ch.name,
        "sport": ch.sport,
        "source": ch.source,
        "distance_m": round(ch.distance_m),
        "mode": ch.mode,
        "target_s": ch.target_s,
        "deadline": ch.deadline.isoformat(),
        "days_left": (ch.deadline - today_local()).days,
        "status": ch.status,
        "role": "challenger" if me == ch.challenger_id else "opponent",
        "other": {
            "user_id": other_id,
            "display_name": other.display_name if other else "Alguien",
            "handle": other.handle if other else "",
        },  # fmt: skip
        "my_best_s": mine_best,
        "their_best_s": their_best,
        "winner": None if ch.winner_id is None else ("me" if ch.winner_id == me else "other"),
        "created_at": ch.created_at.isoformat(),
    }
    if full:
        out["geometry"] = [p[:2] for p in ch.geometry]
        out["can_rematch"] = ch.status == "finished"
    return out


def list_for(session: Session, me: int) -> dict:
    rows = session.exec(select(RouteChallenge).where(
        or_(RouteChallenge.challenger_id == me, RouteChallenge.opponent_id == me)
    ).order_by(RouteChallenge.created_at.desc()).limit(60)).all()  # type: ignore[attr-defined]  # fmt: skip
    profiles = _profiles(session, {r.challenger_id for r in rows} | {r.opponent_id for r in rows})
    groups: dict[str, list[dict]] = {"incoming": [], "outgoing": [], "active": [], "history": []}
    for r in rows:
        item = _out(r, me, profiles)
        if r.status == "pending":
            groups["incoming" if r.opponent_id == me else "outgoing"].append(item)
        elif r.status == "active":
            groups["active"].append(item)
        else:
            groups["history"].append(item)
    groups["history"] = groups["history"][:30]
    return groups


def detail(session: Session, me: int, challenge_id: int) -> dict:
    ch = _mine(session, me, challenge_id)
    return _out(ch, me, _profiles(session, {ch.challenger_id, ch.opponent_id}), full=True)


def gpx(session: Session, me: int, challenge_id: int) -> tuple[str, bytes]:
    ch = _mine(session, me, challenge_id)
    return ch.name, to_gpx(ch.name, [[p[0], p[1], p[2] if len(p) > 2 else None] for p in ch.geometry])


def save_route(session: Session, me: int, challenge_id: int) -> int:
    """Copia el recorrido a «Mis rutas» para mandarlo al reloj con una sesión del plan."""
    ch = _mine(session, me, challenge_id)
    poly = [[p[0], p[1], p[2] if len(p) > 2 else None] for p in ch.geometry]
    cum = seg_svc._polyline_cum(poly)
    alts = [p[2] for p in poly]
    route = PlannedRoute(
        user_id=me, name=f"Reto: {ch.name}"[:120], mode=ROUTE_MODE.get(ch.sport, "asfalto"),
        waypoints=[poly[0][:2], poly[-1][:2]], geometry=poly,
        profile=[[round(d), a] for d, a in zip(cum, alts, strict=True) if a is not None],
        surfaces=[], waytypes=[], distance_m=round(ch.distance_m),
        ascent_m=round(seg_svc.elevation_gain(alts)),
        descent_m=round(seg_svc.elevation_gain(list(reversed(alts)))),
    )  # fmt: skip
    session.add(route)
    session.commit()
    session.refresh(route)
    return route.id


def rematch(session: Session, me: int, challenge_id: int, days: int = 7) -> dict:
    """Devuelve el reto con el mismo recorrido: tu mejor marca en él es el tiempo a batir."""
    ch = _mine(session, me, challenge_id)
    if ch.status != "finished":
        raise SocialError(409, "CHALLENGE_STATE", "La revancha llega cuando el reto ha terminado.")
    other = ch.opponent_id if me == ch.challenger_id else ch.challenger_id
    my_profile, _ = _check_pair(session, me, other)
    best = ch.challenger_best_s if me == ch.challenger_id else ch.opponent_best_s
    ref = ch.challenger_ref if me == ch.challenger_id else ch.opponent_ref
    new = RouteChallenge(
        challenger_id=me, opponent_id=other, source=ch.source, source_id=ch.source_id, name=ch.name,
        sport=ch.sport, geometry=ch.geometry, distance_m=ch.distance_m, mode="beat_time" if best else "fastest",
        target_s=best, challenger_best_s=best, challenger_ref=ref,
        deadline=today_local() + timedelta(days=max(1, min(MAX_DAYS, days))),
    )  # fmt: skip
    session.add(new)
    session.commit()
    session.refresh(new)
    social._notify(session, other, f"rch:{new.id}:new", "🔁 ¡Revancha!",
                   f"{my_profile.display_name} te devuelve el reto «{new.name}»: {_goal_text(new)}.",
                   f"/social/retos/{new.id}")  # fmt: skip
    return detail(session, me, new.id)
