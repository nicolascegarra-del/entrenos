"""
Tramos: detección de pasadas, clasificación abierta y anónima, creación y recorridos populares.

Detección de una pasada por un tramo en una actividad:
1. Candidatos: tramos activos del mismo deporte cuya caja (bbox) cruza la de la actividad.
2. La pista pasa a ≤ ENDPOINT_M del inicio y, después, a ≤ ENDPOINT_M del fin.
3. La distancia recorrida entre ambos puntos está dentro de ±LEN_TOL del tramo y el trazado lo sigue:
   remuestreados los dos a CMP_POINTS puntos, la separación media es ≤ MEAN_DEV_M en los dos sentidos.
4. El tiempo es la diferencia del canal `time` entre ambos puntos. Se descartan velocidades imposibles.
Una actividad puede pasar varias veces por el mismo tramo; el sentido contrario no cuenta.

Clasificación (quién aparece y cómo):
- Tú siempre (aunque no participes: «serías el 5º»).
- Las personas que sigues (aceptado y sin bloqueo) con su nombre, si la actividad no es «Solo yo».
- En la clasificación abierta, además, quien ha dado su consentimiento (`segments_public`) con una
  actividad que no es «Solo yo», con un alias («Atleta 4821») estable para ese tramo y quien mira.
- Nunca se muestran FC, trazados ajenos, hora exacta (solo el mes) ni perfiles de desconocidos.
"""

import bisect
import hashlib
import hmac
import logging
import math
import statistics
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, func, or_
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, delete, select

from app.core.config import get_settings
from app.models import (
    Activity,
    ActivityStream,
    PlannedRoute,
    Segment,
    SegmentEffort,
    SegmentReport,
    SegmentStar,
    SocialProfile,
)
from app.services import social
from app.services.es_format import num
from app.services.plan_steps import family_members, sport_family
from app.services.routes import deviations, haversine, same_route, signature
from app.services.social import SocialError

logger = logging.getLogger(__name__)

SPORTS = ("running", "cycling")
INDOOR = {"treadmill_running", "indoor_running", "indoor_cycling", "virtual_ride"}
MIN_LEN_M = 200
MAX_LEN_M = 50_000
ENDPOINT_M = 25
MEAN_DEV_M = 30
LEN_TOL = 0.10
MAX_SPEED_MS = {"running": 25 / 3.6, "cycling": 90 / 3.6}
POLY_MAX = 200
CMP_POINTS = 50
DUP_ENDS_M = 30
DUP_MEAN_M = 20
TOP_N = 10
HIST_BINS = 12
DAILY_CREATE_LIMIT = 20
AUTO_HIDE_REPORTS = 3
AUTO_MIN_PEOPLE = 5
AUTO_TRIM_M = 300
AUTO_DAYS = 90
BBOX_MARGIN_DEG = 0.01  # ~1 km: la huella de 64 puntos puede saltarse un tramo corto
ROUTE_MODES = {"asfalto": "running", "trail": "running", "bici": "cycling", "mtb": "cycling"}
PERIODS = ("all", "year", "month", "week")
LEGEND_DAYS = 90
LEGEND_MIN = 3  # pasadas mínimas en 90 días para ser leyenda local
SCOPES = ("all", "friends")


# ─── Pistas ──────────────────────────────────────────────────────────────────


@dataclass
class Track:
    """Puntos GPS válidos con su distancia acumulada (monótona) y los canales en esos mismos índices."""

    pts: list[tuple[float, float]]
    cum: list[float]
    t: list[float | None]
    alt: list[float | None]
    hr: list[float | None]
    idx: list[int]  # índice original en los streams


def _value(values: list | None, i: int) -> float | None:
    return values[i] if values and i < len(values) else None


def build_track(lat: list, lon: list, dist: list | None = None, time: list | None = None,
                alt: list | None = None, hr: list | None = None) -> Track:  # fmt: skip
    """Pista a partir de los canales (sin GPS o con (0, 0) el punto se ignora)."""
    tr = Track([], [], [], [], [], [])
    for i, (la, lo) in enumerate(zip(lat or [], lon or [], strict=False)):
        if la is None or lo is None or (la == 0 and lo == 0):
            continue
        d = _value(dist, i)
        if d is None:
            d = (tr.cum[-1] + haversine(tr.pts[-1], (la, lo))) if tr.pts else 0.0
        if tr.cum and d < tr.cum[-1]:
            d = tr.cum[-1]
        tr.pts.append((la, lo))
        tr.cum.append(float(d))
        tr.t.append(_value(time, i))
        tr.alt.append(_value(alt, i))
        tr.hr.append(_value(hr, i))
        tr.idx.append(i)
    return tr


def load_track(session: Session, activity_id: int) -> Track:
    rows = session.exec(select(ActivityStream).where(
        ActivityStream.activity_id == activity_id,
        col(ActivityStream.channel).in_(["lat", "lon", "distance", "time", "altitude", "hr"]),
    )).all()  # fmt: skip
    ch = {r.channel: r.values for r in rows}
    return build_track(ch.get("lat", []), ch.get("lon", []), ch.get("distance"), ch.get("time"),
                       ch.get("altitude"), ch.get("hr"))  # fmt: skip


def route_track(route: PlannedRoute) -> Track:
    """Pista de una ruta planificada (sin tiempos)."""
    geo = route.geometry or []
    return build_track([p[0] for p in geo], [p[1] for p in geo], alt=[p[2] if len(p) > 2 else None for p in geo])


def _interp(xs: list[float], ys: list[float | None], x: float) -> float | None:
    i = bisect.bisect_left(xs, x)
    if i <= 0:
        return ys[0] if ys else None
    if i >= len(xs):
        return ys[-1]
    a, b = ys[i - 1], ys[i]
    if a is None or b is None:
        return a if b is None else b
    if xs[i] == xs[i - 1]:
        return b
    return a + (b - a) * (x - xs[i - 1]) / (xs[i] - xs[i - 1])


def resample(tr: Track, start_m: float, end_m: float, n: int) -> list[list[float | None]]:
    """`n` puntos [lat, lon, alt] a distancias iguales entre `start_m` y `end_m` de la pista."""
    lats = [p[0] for p in tr.pts]
    lons = [p[1] for p in tr.pts]
    out = []
    for k in range(n):
        x = start_m + (end_m - start_m) * k / (n - 1)
        alt = _interp(tr.cum, tr.alt, x)
        out.append([round(_interp(tr.cum, lats, x), 6), round(_interp(tr.cum, lons, x), 6),  # type: ignore[arg-type]
                    None if alt is None else round(alt, 1)])  # fmt: skip
    return out


def _polyline_cum(poly: list[list]) -> list[float]:
    cum = [0.0]
    for a, b in zip(poly, poly[1:], strict=False):
        cum.append(cum[-1] + haversine((a[0], a[1]), (b[0], b[1])))
    return cum


def _poly_track(poly: list[list]) -> Track:
    return build_track([p[0] for p in poly], [p[1] for p in poly], alt=[p[2] if len(p) > 2 else None for p in poly])


def elevation_gain(alts: list[float | None], threshold: float = 2.0) -> float:
    """Desnivel positivo con histéresis (el ruido de la altitud no suma)."""
    gain, ref = 0.0, None
    for a in alts:
        if a is None:
            continue
        if ref is None or a < ref:
            ref = a
        elif a - ref >= threshold:
            gain += a - ref
            ref = a
    return round(gain, 1)


def _bbox(points: list) -> tuple[float, float, float, float]:
    lats, lons = [p[0] for p in points], [p[1] for p in points]
    return min(lats), max(lats), min(lons), max(lons)


def fmt_time(seconds: float | None) -> str:
    """«4:31» o «1:02:05»."""
    if seconds is None:
        return "—"
    s = round(seconds)
    h, rest = divmod(s, 3600)
    m, sec = divmod(rest, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"


# ─── Detección ───────────────────────────────────────────────────────────────


def _passes_near(tr: Track, target: tuple[float, float], radius: float) -> list[int]:
    """Índice más cercano de cada paso por `target` (cada racha de puntos dentro del radio cuenta una vez)."""
    out: list[int] = []
    best: int | None = None
    best_d = math.inf
    for i, p in enumerate(tr.pts):
        d = haversine(p, target)
        if d <= radius:
            if best is None or d < best_d:
                best, best_d = i, d
        elif best is not None:
            out.append(best)
            best, best_d = None, math.inf
    if best is not None:
        out.append(best)
    return out


def _mean_dev(a: list[list], b: list[list]) -> float:
    d = deviations(a, b)
    return sum(d) / len(d)


def follows(tr: Track, i: int, j: int, poly: list[list]) -> bool:
    """¿El trozo i..j de la pista sigue la polilínea del tramo? (separación media en los dos sentidos)."""
    a = resample(tr, tr.cum[i], tr.cum[j], CMP_POINTS)
    pt = _poly_track(poly)
    b = resample(pt, 0, pt.cum[-1], CMP_POINTS)
    return _mean_dev(a, b) <= MEAN_DEV_M and _mean_dev(b, a) <= MEAN_DEV_M


def find_efforts(tr: Track, seg: Segment, timed: bool = True) -> list[tuple[int, int, float | None]]:
    """
    Pasadas por el tramo dentro de la pista: [(índice inicio, índice fin, segundos)].

    Args:
        tr: Pista de la actividad.
        seg: Tramo (polilínea, distancia y deporte).
        timed: Si hace falta el tiempo (las rutas planificadas no tienen).
    """
    if len(tr.pts) < 2 or len(seg.polyline) < 2:
        return []
    start = (seg.polyline[0][0], seg.polyline[0][1])
    end = (seg.polyline[-1][0], seg.polyline[-1][1])
    starts, ends = _passes_near(tr, start, ENDPOINT_M), _passes_near(tr, end, ENDPOINT_M)
    out: list[tuple[int, int, float | None]] = []
    last_end = -1
    for i in starts:
        if i <= last_end:
            continue
        for j in ends:
            if j <= i:
                continue
            length = tr.cum[j] - tr.cum[i]
            if length < seg.distance_m * (1 - LEN_TOL):
                continue
            if length > seg.distance_m * (1 + LEN_TOL):
                break
            if not follows(tr, i, j, seg.polyline):
                continue
            elapsed = None
            if timed:
                t0, t1 = tr.t[i], tr.t[j]
                if t0 is None or t1 is None or t1 <= t0:
                    break
                elapsed = float(t1 - t0)
                if seg.distance_m / elapsed > MAX_SPEED_MS.get(seg.sport, math.inf):
                    break  # velocidad imposible: GPS roto o en coche
            out.append((i, j, elapsed))
            last_end = j
            break
    return out


def eligible_family(activity: Activity) -> str | None:
    """Familia del deporte si la actividad puede tener tramos (con GPS, no manual ni en interior)."""
    if activity.source == "manual" or activity.sport in INDOOR:
        return None
    family = sport_family(activity.sport)
    return family if family in SPORTS else None


def _overlapping(session: Session, family: str, box: tuple[float, float, float, float]) -> list[Segment]:
    min_lat, max_lat, min_lon, max_lon = box
    return list(session.exec(select(Segment).where(
        Segment.sport == family, Segment.status == "active",
        Segment.min_lat <= max_lat, Segment.max_lat >= min_lat,
        Segment.min_lon <= max_lon, Segment.max_lon >= min_lon,
    )).all())  # fmt: skip


def _public_effort_clause() -> Any:
    """Pasadas que cuentan en la clasificación abierta: consentimiento y actividad no «Solo yo»."""
    return and_(SocialProfile.segments_public.is_(True), Activity.visibility == "followers")  # type: ignore[attr-defined]


def _public_leader(session: Session, segment_id: int) -> tuple[int, float] | None:
    row = session.exec(
        select(SegmentEffort.user_id, SegmentEffort.elapsed_s)
        .join(Activity, Activity.id == SegmentEffort.activity_id)
        .join(SocialProfile, SocialProfile.user_id == SegmentEffort.user_id)
        .where(SegmentEffort.segment_id == segment_id, _public_effort_clause())
        .order_by(SegmentEffort.elapsed_s, SegmentEffort.id)
        .limit(1)
    ).first()
    return (row[0], row[1]) if row else None


def match_activity(session: Session, activity: Activity, segments: list[Segment] | None = None,
                   notify: bool = True) -> list[SegmentEffort]:  # fmt: skip
    """
    Detecta las pasadas de una actividad por los tramos (todos los que cruzan su caja, o los dados) y las
    guarda (sustituye las anteriores de esa actividad en esos tramos). Avisa a quien pierde el 1º puesto.
    """
    family = eligible_family(activity)
    if family is None:
        return []
    tr = load_track(session, activity.id)
    if len(tr.pts) < 2:
        return []
    candidates = segments if segments is not None else _overlapping(session, family, _bbox(tr.pts))
    created: list[SegmentEffort] = []
    for seg in candidates:
        if seg.sport != family or seg.status != "active" or seg.distance_m > tr.cum[-1] * (1 + LEN_TOL):
            continue
        found = find_efforts(tr, seg)
        prev = _public_leader(session, seg.id) if notify and found else None
        prev_legend = _public_legend(session, seg.id) if notify and found else None
        session.exec(delete(SegmentEffort).where(
            SegmentEffort.activity_id == activity.id, SegmentEffort.segment_id == seg.id
        ))  # fmt: skip
        new = []
        for i, j, elapsed in found:
            hrs = [h for h in tr.hr[i : j + 1] if h]
            new.append(SegmentEffort(
                segment_id=seg.id, activity_id=activity.id, user_id=activity.user_id, elapsed_s=round(elapsed, 1),
                start_idx=tr.idx[i], end_idx=tr.idx[j], avg_hr=round(sum(hrs) / len(hrs), 1) if hrs else None,
                start_time=activity.start_time + timedelta(seconds=tr.t[i] or 0),
            ))  # fmt: skip
        session.add_all(new)
        session.commit()
        created.extend(new)
        if notify and new:
            _notify_lost_lead(session, seg, prev, activity.user_id)
            _notify_legend(session, seg, prev_legend)
    return created


def _notify_lost_lead(session: Session, seg: Segment, prev: tuple[int, float] | None, new_user: int) -> None:
    now = _public_leader(session, seg.id)
    if prev is None or now is None or now[0] != new_user or prev[0] == new_user or now[1] >= prev[1]:
        return
    social._notify(
        session,
        prev[0],
        f"seg:{seg.id}:lost:{prev[0]}:{round(now[1])}",
        "Te han quitado el 1º puesto",
        f"Alguien ha bajado tu tiempo en «{seg.name}»: {fmt_time(now[1])} frente a tu {fmt_time(prev[1])}.",
        f"/social/tramos/{seg.id}",
    )


def match_new(session: Session, user_id: int, since: datetime) -> int:
    """Tras sincronizar: pasadas de las actividades nuevas de la persona (desde `since`)."""
    from app.services import group_challenges, meetups, route_challenges

    acts = session.exec(select(Activity).where(Activity.user_id == user_id, Activity.created_at >= since)).all()
    total = 0
    for a in acts:
        total += len(match_activity(session, a))
        for hook in (route_challenges.match_activity, meetups.link_activity):  # retos con recorrido y quedadas
            try:
                hook(session, a)
            except Exception:  # noqa: BLE001 - un reto o una quedada no deben romper los tramos
                session.rollback()
                logger.warning("No se pudo enlazar una actividad", extra={"hook": hook.__module__})
    if acts:
        try:
            group_challenges.check_user(session, user_id)  # progreso de sus retos de grupo
        except Exception:  # noqa: BLE001
            session.rollback()
            logger.warning("No se pudo actualizar los retos de grupo")
    return total


def _activities_for(session: Session, seg: Segment, user_ids: list[int] | None) -> list[Activity]:
    sports = family_members(seg.sport) - INDOOR
    q = select(Activity).where(
        col(Activity.sport).in_(sports), Activity.source != "manual",
        Activity.distance_m >= seg.distance_m * (1 - LEN_TOL),
    )  # fmt: skip
    if user_ids is not None:
        q = q.where(col(Activity.user_id).in_(user_ids))
    else:
        q = q.where(col(Activity.user_id).in_(select(SocialProfile.user_id)))
    return list(session.exec(q.order_by(Activity.start_time)).all())


def backfill_segment(session: Session, seg: Segment, user_ids: list[int] | None = None) -> int:
    """
    Busca pasadas antiguas por un tramo nuevo (de `user_ids` o de todas las personas con perfil social).
    Filtra primero con la huella del recorrido (64 puntos, guardada) para no cargar pistas de más.
    """
    min_lat, max_lat = seg.min_lat - BBOX_MARGIN_DEG, seg.max_lat + BBOX_MARGIN_DEG
    min_lon, max_lon = seg.min_lon - BBOX_MARGIN_DEG, seg.max_lon + BBOX_MARGIN_DEG
    count = 0
    for a in _activities_for(session, seg, user_ids):
        sig = signature(session, a)
        if not sig:
            continue
        b = _bbox(sig)
        if b[0] > max_lat or b[1] < min_lat or b[2] > max_lon or b[3] < min_lon:
            continue
        count += len(match_activity(session, a, [seg], notify=False))
    session.commit()
    return count


def queue_backfill(session: Session, seg: Segment, me: int) -> None:
    """Las pasadas de quien crea el tramo, al momento; las del resto, en segundo plano."""
    backfill_segment(session, seg, [me])
    try:
        from app.tasks.segments import backfill_task

        backfill_task.delay(seg.id)
    except Exception:  # noqa: BLE001 - sin cola (tests, CI): solo se calculan las propias
        logger.warning("No se pudo encolar la búsqueda de pasadas del tramo")


# ─── Permisos y clasificación ────────────────────────────────────────────────


def _alias(segment_id: int, viewer_id: int, user_id: int) -> str:
    """Alias estable para ese tramo y quien mira: no permite seguir a nadie entre tramos ni entre personas."""
    key = get_settings().jwt_secret_key.encode()
    digest = hmac.new(key, f"seg:{segment_id}:{viewer_id}:{user_id}".encode(), hashlib.sha256).hexdigest()
    return f"Atleta {int(digest[:8], 16) % 9000 + 1000}"


def _friends(session: Session, viewer_id: int) -> dict[int, SocialProfile]:
    """Personas que sigo (aceptado, sin bloqueo y con perfil): las únicas que salen con nombre."""
    mine, theirs = social._blocked_with(viewer_id)
    rows = session.exec(select(SocialProfile).where(
        col(SocialProfile.user_id).in_(social._followees(viewer_id)),
        col(SocialProfile.user_id).not_in(mine), col(SocialProfile.user_id).not_in(theirs),
    )).all()  # fmt: skip
    return {p.user_id: p for p in rows}


def _since(period: str, now: datetime | None = None) -> datetime | None:
    """Inicio del año, mes o semana en curso (medianoche de Madrid, no UTC), en UTC; None si es «Todos»."""
    local = (now or datetime.now(UTC)).astimezone(social.TZ)
    if period == "year":
        start = local.replace(month=1, day=1)
    elif period == "month":
        start = local.replace(day=1)
    elif period == "week":
        start = local - timedelta(days=local.weekday())
    else:
        return None
    return start.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)


def _visibility(viewer_id: int, scope: str = "all") -> Any:
    """
    Pasadas que `viewer_id` puede ver (con `Activity` y `SocialProfile` unidas): las suyas, las de quien
    sigue y, en «all», las de quien participa en la clasificación abierta. Nunca «Solo yo» ni bloqueos.
    """
    friends = social._followees(viewer_id)
    mine, theirs = social._blocked_with(viewer_id)
    who = [col(SegmentEffort.user_id).in_(friends)]
    if scope == "all":
        who.append(SocialProfile.segments_public.is_(True))  # type: ignore[attr-defined]
    visible_others = and_(
        Activity.visibility == "followers",
        col(SegmentEffort.user_id).not_in(mine), col(SegmentEffort.user_id).not_in(theirs),
        or_(*who),
    )  # fmt: skip
    return or_(SegmentEffort.user_id == viewer_id, visible_others)


def board(session: Session, segment_id: int, viewer_id: int, scope: str = "all", period: str = "all",
          now: datetime | None = None) -> list[tuple[int, float, datetime]]:  # fmt: skip
    """Mejor pasada de cada persona visible para `viewer_id`, de la más rápida a la más lenta."""
    q = (
        select(SegmentEffort.user_id, SegmentEffort.elapsed_s, SegmentEffort.start_time)
        .join(Activity, Activity.id == SegmentEffort.activity_id)
        .outerjoin(SocialProfile, SocialProfile.user_id == SegmentEffort.user_id)
        .where(SegmentEffort.segment_id == segment_id, _visibility(viewer_id, scope))
        .order_by(SegmentEffort.elapsed_s, SegmentEffort.id)
    )
    since = _since(period, now)
    if since is not None:
        q = q.where(SegmentEffort.start_time >= since)
    best: dict[int, tuple[int, float, datetime]] = {}
    for uid, elapsed, start in session.exec(q).all():
        best.setdefault(uid, (uid, elapsed, start))
    return list(best.values())


def _ranked(rows: list[tuple[int, float, datetime]]) -> list[tuple[int, tuple[int, float, datetime]]]:
    """Puesto con empates (mismo tiempo, mismo puesto: 1, 2, 2, 4)."""
    out, rank, prev = [], 0, None
    for pos, row in enumerate(rows, start=1):
        if row[1] != prev:
            rank, prev = pos, row[1]
        out.append((rank, row))
    return out


def _histogram(times: list[float]) -> list[dict]:
    if not times:
        return []
    lo, hi = min(times), max(times)
    if hi - lo < 1:
        return [{"from_s": round(lo), "to_s": round(hi), "count": len(times)}]
    width = (hi - lo) / HIST_BINS
    counts = [0] * HIST_BINS
    for t in times:
        counts[min(HIST_BINS - 1, int((t - lo) / width))] += 1
    return [{"from_s": round(lo + k * width), "to_s": round(lo + (k + 1) * width), "count": c}
            for k, c in enumerate(counts)]  # fmt: skip


def _active_segment(session: Session, segment_id: int) -> Segment:
    seg = session.get(Segment, segment_id)
    if seg is None or seg.status != "active":
        raise SocialError(404, "NOT_FOUND", "Tramo no encontrado.")
    return seg


# ─── Leyenda local ───────────────────────────────────────────────────────────


def _legend_pick(rows: list[tuple[int, int, datetime]]) -> tuple[int, int] | None:
    """Quien más pasadas tiene (desempate: quien llegó antes a su última pasada), con el mínimo exigido."""
    if not rows:
        return None
    uid, count, _ = min(rows, key=lambda r: (-r[1], r[2]))
    return (uid, count) if count >= LEGEND_MIN else None


def legend_counts(session: Session, segment_ids: list[int], viewer_id: int,
                  now: datetime | None = None) -> dict[int, list[tuple[int, int, datetime]]]:  # fmt: skip
    """Pasadas de los últimos 90 días por tramo y persona, solo de quien `viewer_id` puede ver."""
    if not segment_ids:
        return {}
    since = (now or datetime.now(UTC)) - timedelta(days=LEGEND_DAYS)
    rows = session.exec(
        select(SegmentEffort.segment_id, SegmentEffort.user_id, func.count(), func.max(SegmentEffort.start_time))
        .join(Activity, Activity.id == SegmentEffort.activity_id)
        .outerjoin(SocialProfile, SocialProfile.user_id == SegmentEffort.user_id)
        .where(col(SegmentEffort.segment_id).in_(segment_ids), SegmentEffort.start_time >= since,
               _visibility(viewer_id, "all"))
        .group_by(SegmentEffort.segment_id, SegmentEffort.user_id)
    ).all()  # fmt: skip
    out: dict[int, list[tuple[int, int, datetime]]] = {}
    for sid, uid, count, last in rows:
        out.setdefault(sid, []).append((uid, count, last))
    return out


def _public_legend(session: Session, segment_id: int, now: datetime | None = None) -> tuple[int, int] | None:
    """Leyenda de la clasificación abierta (solo con consentimiento): para los avisos de corona."""
    since = (now or datetime.now(UTC)) - timedelta(days=LEGEND_DAYS)
    rows = session.exec(
        select(SegmentEffort.user_id, func.count(), func.max(SegmentEffort.start_time))
        .join(Activity, Activity.id == SegmentEffort.activity_id)
        .join(SocialProfile, SocialProfile.user_id == SegmentEffort.user_id)
        .where(SegmentEffort.segment_id == segment_id, SegmentEffort.start_time >= since, _public_effort_clause())
        .group_by(SegmentEffort.user_id)
    ).all()
    return _legend_pick([(u, c, t) for u, c, t in rows])


def _notify_legend(session: Session, seg: Segment, prev: tuple[int, int] | None) -> None:
    now = _public_legend(session, seg.id)
    if now is None or (prev is not None and prev[0] == now[0]):
        return
    social._notify(session, now[0], f"seg:{seg.id}:legend:{now[0]}:{now[1]}", "👑 Eres la leyenda local",
                   f"Nadie ha pasado más que tú por «{seg.name}»: {now[1]} veces en 90 días.",
                   f"/social/tramos/{seg.id}")  # fmt: skip
    if prev is not None:
        social._notify(session, prev[0], f"seg:{seg.id}:legend-lost:{prev[0]}:{now[1]}", "Te han quitado la corona",
                       f"Alguien ha pasado más veces que tú por «{seg.name}» ({now[1]} en 90 días).",
                       f"/social/tramos/{seg.id}")  # fmt: skip


def leaderboard(session: Session, viewer_id: int, segment_id: int, scope: str = "all", period: str = "all",
                now: datetime | None = None) -> dict:  # fmt: skip
    """Clasificación del tramo tal como la ve `viewer_id` (ver el docstring del módulo)."""
    seg = _active_segment(session, segment_id)
    rows = board(session, seg.id, viewer_id, scope, period, now)
    friends = _friends(session, viewer_id)
    me_profile = social.get_profile(session, viewer_id)

    def entry(rank: int, row: tuple[int, float, datetime]) -> dict:
        uid, elapsed, start = row
        friend = friends.get(uid)
        return {
            "rank": rank,
            "elapsed_s": elapsed,
            "month": start.strftime("%Y-%m"),
            "is_me": uid == viewer_id,
            "person": {"user_id": uid, "display_name": friend.display_name, "handle": friend.handle}
            if friend and uid != viewer_id else None,
            "alias": None if uid == viewer_id or friend else _alias(seg.id, viewer_id, uid),
        }  # fmt: skip

    ranked = _ranked(rows)
    entries = [entry(r, row) for r, row in ranked]
    counts = legend_counts(session, [seg.id], viewer_id, now).get(seg.id, [])
    pick = _legend_pick(counts)
    legend = None
    if pick is not None:
        uid, count = pick
        friend = friends.get(uid)
        legend = {
            "count": count,
            "is_me": uid == viewer_id,
            "person": {"user_id": uid, "display_name": friend.display_name, "handle": friend.handle}
            if friend and uid != viewer_id else None,
            "alias": None if uid == viewer_id or friend else _alias(seg.id, viewer_id, uid),
        }  # fmt: skip
    me = next((e for e in entries if e["is_me"]), None)
    total = len(entries)
    times = [row[1] for row in rows]
    return {
        "segment_id": seg.id,
        "scope": scope,
        "period": period,
        "total": total,
        "best_s": times[0] if times else None,
        "median_s": round(statistics.median(times), 1) if times else None,
        "histogram": _histogram(times),
        "top": entries[:TOP_N],
        "friends": [e for e in entries if e["person"]],
        "me": me,
        "percentile": math.ceil(me["rank"] / total * 100) if me and total else None,
        "me_public": bool(me_profile and me_profile.segments_public),
        "legend": legend,
        "my_legend_count": next((c for u, c, _ in counts if u == viewer_id), 0),
    }


def _public_board(session: Session, segment_id: int) -> dict[int, float]:
    """Mejor tiempo de cada participante de la clasificación abierta (sin amigos ni la propia persona)."""
    rows = session.exec(
        select(SegmentEffort.user_id, func.min(SegmentEffort.elapsed_s))
        .join(Activity, Activity.id == SegmentEffort.activity_id)
        .join(SocialProfile, SocialProfile.user_id == SegmentEffort.user_id)
        .where(SegmentEffort.segment_id == segment_id, _public_effort_clause())
        .group_by(SegmentEffort.user_id)
    ).all()
    return {uid: t for uid, t in rows}


def overall_rank(public: dict[int, float], user_id: int, elapsed: float) -> tuple[int, int]:
    """(puesto, total) de un tiempo en la clasificación abierta, contando a su dueño aunque no participe."""
    others = {u: t for u, t in public.items() if u != user_id}
    rank = 1 + sum(1 for t in others.values() if t < elapsed)
    return rank, len(others) + 1


def activity_efforts(session: Session, viewer_id: int, activity_id: int) -> list[dict]:
    """Tramos recorridos en una actividad, con récord personal y puesto (la FC solo para su dueño)."""
    activity = social.visible_activity(session, viewer_id, activity_id)
    rows = session.exec(
        select(SegmentEffort, Segment)
        .join(Segment, Segment.id == SegmentEffort.segment_id)
        .where(SegmentEffort.activity_id == activity.id, Segment.status == "active")
        .order_by(SegmentEffort.start_idx)
    ).all()
    out = []
    for eff, seg in rows:
        mine = sorted(session.exec(select(SegmentEffort.elapsed_s).where(
            SegmentEffort.segment_id == seg.id, SegmentEffort.user_id == activity.user_id
        )).all())  # fmt: skip
        personal_rank = 1 + sum(1 for t in mine if t < eff.elapsed_s)
        rank, total = overall_rank(_public_board(session, seg.id), activity.user_id, eff.elapsed_s)
        out.append({
            "effort_id": eff.id,
            "segment": segment_brief(seg),
            "elapsed_s": eff.elapsed_s,
            "avg_hr": eff.avg_hr if activity.user_id == viewer_id else None,
            "personal_rank": personal_rank,
            "personal_count": len(mine),
            "is_pr": personal_rank == 1,
            "rank": rank,
            "total": total,
        })  # fmt: skip
    return out


def pr_counts(session: Session, activity_ids: list[int]) -> dict[int, int]:
    """Para el feed: cuántos récords personales de tramo hay en cada actividad (una consulta)."""
    if not activity_ids:
        return {}
    best = (
        select(SegmentEffort.user_id, SegmentEffort.segment_id, func.min(SegmentEffort.elapsed_s).label("best"))
        .group_by(SegmentEffort.user_id, SegmentEffort.segment_id)
        .subquery()
    )
    rows = session.exec(
        select(SegmentEffort.activity_id, func.count(func.distinct(SegmentEffort.segment_id)))
        .join(
            best,
            and_(
                best.c.user_id == SegmentEffort.user_id,
                best.c.segment_id == SegmentEffort.segment_id,
                best.c.best == SegmentEffort.elapsed_s,
            ),
        )  # fmt: skip
        .where(col(SegmentEffort.activity_id).in_(activity_ids))
        .group_by(SegmentEffort.activity_id)
    ).all()
    return dict(rows)


# ─── Listados y detalle ──────────────────────────────────────────────────────


def segment_brief(seg: Segment) -> dict:
    return {
        "id": seg.id,
        "name": seg.name,
        "sport": seg.sport,
        "distance_m": round(seg.distance_m),
        "elev_gain_m": seg.elev_gain_m,
        "avg_grade": seg.avg_grade,
        "source": seg.source,
        "start": seg.polyline[0][:2] if seg.polyline else None,
    }


def _my_bests(session: Session, me: int, ids: list[int]) -> dict[int, tuple[float, int]]:
    if not ids:
        return {}
    rows = session.exec(
        select(SegmentEffort.segment_id, func.min(SegmentEffort.elapsed_s), func.count())
        .where(SegmentEffort.user_id == me, col(SegmentEffort.segment_id).in_(ids))
        .group_by(SegmentEffort.segment_id)
    ).all()
    return {sid: (best, n) for sid, best, n in rows}


def _people(session: Session, ids: list[int]) -> dict[int, int]:
    if not ids:
        return {}
    rows = session.exec(
        select(SegmentEffort.segment_id, func.count(func.distinct(SegmentEffort.user_id)))
        .where(col(SegmentEffort.segment_id).in_(ids))
        .group_by(SegmentEffort.segment_id)
    ).all()
    return dict(rows)


def _starred(session: Session, me: int, ids: list[int]) -> set[int]:
    if not ids:
        return set()
    return set(session.exec(select(SegmentStar.segment_id).where(
        SegmentStar.user_id == me, col(SegmentStar.segment_id).in_(ids)
    )).all())  # fmt: skip


def _list_out(session: Session, me: int, segs: list[Segment]) -> list[dict]:
    ids = [s.id for s in segs]
    bests, people, stars = _my_bests(session, me, ids), _people(session, ids), _starred(session, me, ids)
    legends = {sid: _legend_pick(rows) for sid, rows in legend_counts(session, ids, me).items()}
    out = []
    for s in segs:
        best = bests.get(s.id)
        out.append({
            **segment_brief(s),
            "polyline": [p[:2] for p in s.polyline],
            "people": people.get(s.id, 0),
            "my_best_s": best[0] if best else None,
            "my_count": best[1] if best else 0,
            "starred": s.id in stars,
            "mine": s.creator_id == me,
            "legend_me": (legends.get(s.id) or (None,))[0] == me,
        })  # fmt: skip
    return out


def explore(session: Session, me: int, box: tuple[float, float, float, float] | None, q: str = "",
            sport: str | None = None, limit: int = 100) -> list[dict]:  # fmt: skip
    """Tramos activos en la zona del mapa (o por nombre), los más recorridos primero."""
    stmt = select(Segment).where(Segment.status == "active")
    if box is not None:
        min_lat, max_lat, min_lon, max_lon = box
        stmt = stmt.where(Segment.min_lat <= max_lat, Segment.max_lat >= min_lat,
                          Segment.min_lon <= max_lon, Segment.max_lon >= min_lon)  # fmt: skip
    term = social.clean_text(q, 60)
    if term:
        stmt = stmt.where(col(Segment.name).ilike(f"%{social._like_escape(term)}%", escape="\\"))
    if sport in SPORTS:
        stmt = stmt.where(Segment.sport == sport)
    count = select(func.count(SegmentEffort.id)).where(SegmentEffort.segment_id == Segment.id).scalar_subquery()
    segs = list(session.exec(stmt.order_by(count.desc(), Segment.id.desc()).limit(limit)).all())  # type: ignore[union-attr]
    return _list_out(session, me, segs)


def mine(session: Session, me: int) -> list[dict]:
    """Tramos creados, con estrella o recorridos por mí (los últimos 200)."""
    ids = select(SegmentEffort.segment_id).where(SegmentEffort.user_id == me)
    starred = select(SegmentStar.segment_id).where(SegmentStar.user_id == me)
    segs = list(session.exec(select(Segment).where(
        Segment.status == "active",
        or_(Segment.creator_id == me, col(Segment.id).in_(ids), col(Segment.id).in_(starred)),
    ).order_by(Segment.id.desc()).limit(200)).all())  # fmt: skip
    return _list_out(session, me, segs)


def detail(session: Session, me: int, segment_id: int) -> dict:
    seg = _active_segment(session, segment_id)
    poly = seg.polyline
    cum = _polyline_cum(poly)
    item = _list_out(session, me, [seg])[0]
    efforts = session.exec(select(SegmentEffort).where(
        SegmentEffort.segment_id == seg.id, SegmentEffort.user_id == me
    ).order_by(SegmentEffort.start_time)).all()  # fmt: skip
    return {
        **item,
        "profile": [[round(d), p[2]] for d, p in zip(cum, poly, strict=True) if len(p) > 2 and p[2] is not None],
        "can_edit": seg.creator_id == me,
        "my_efforts": [
            {
                "id": e.id,
                "activity_id": e.activity_id,
                "elapsed_s": e.elapsed_s,
                "avg_hr": e.avg_hr,
                "date": e.start_time.date().isoformat(),
            }
            for e in efforts
        ],  # fmt: skip
    }


# ─── Crear y moderar ─────────────────────────────────────────────────────────


def _source(session: Session, me: int, activity_id: int | None, route_id: int | None) -> tuple[Track, str, int]:
    """Pista de origen (actividad o ruta propia), su deporte y la zona oculta de sus extremos."""
    if activity_id is not None:
        activity = session.get(Activity, activity_id)
        if activity is None or activity.user_id != me:
            raise SocialError(404, "NOT_FOUND", "Actividad no encontrada.")
        family = eligible_family(activity)
        if family is None:
            raise SocialError(400, "NO_GPS", "Esta actividad no sirve para tramos (sin GPS, manual o en interior).")
        profile = social.get_profile(session, me)
        return load_track(session, activity.id), family, profile.hide_map_ends_m if profile else 300
    route = session.get(PlannedRoute, route_id) if route_id is not None else None
    if route is None or route.user_id != me:
        raise SocialError(404, "NOT_FOUND", "Ruta no encontrada.")
    return route_track(route), ROUTE_MODES.get(route.mode, "running"), 0


def _find_duplicate(session: Session, sport: str, poly: list[list], length: float) -> Segment | None:
    box = _bbox(poly)
    for seg in _overlapping(session, sport, box):
        if abs(seg.distance_m - length) / max(seg.distance_m, length) > LEN_TOL:
            continue
        if haversine(tuple(seg.polyline[0][:2]), tuple(poly[0][:2])) > DUP_ENDS_M:
            continue
        if haversine(tuple(seg.polyline[-1][:2]), tuple(poly[-1][:2])) > DUP_ENDS_M:
            continue
        a, b = _poly_track(seg.polyline), _poly_track(poly)
        ra, rb = resample(a, 0, a.cum[-1], CMP_POINTS), resample(b, 0, b.cum[-1], CMP_POINTS)
        if _mean_dev(ra, rb) < DUP_MEAN_M:
            return seg
    return None


def preview(session: Session, me: int, activity_id: int | None, route_id: int | None, start_m: float,
            end_m: float) -> dict:  # fmt: skip
    """
    Tramo entre `start_m` y `end_m` (metros desde el inicio de la actividad o ruta) sin guardarlo:
    polilínea, distancia, desnivel, pendiente y si ya existe uno igual.

    Raises:
        SocialError: 400 si la longitud no vale o los extremos caen en la zona oculta del mapa.
    """
    tr, family, hide = _source(session, me, activity_id, route_id)
    if len(tr.pts) < 2:
        raise SocialError(400, "NO_GPS", "No hay trazado GPS.")
    total = tr.cum[-1]
    start_m, end_m = max(0.0, start_m), min(total, end_m)
    length = end_m - start_m
    if length < MIN_LEN_M or length > MAX_LEN_M:
        raise SocialError(400, "BAD_LENGTH", f"Un tramo mide entre {MIN_LEN_M} m y {MAX_LEN_M // 1000} km.")
    if start_m < hide or end_m > total - hide:
        raise SocialError(400, "PRIVATE_ZONE",
                          f"El inicio y el fin no pueden estar en los {hide} m ocultos del principio y el final "
                          "del recorrido (protegen dónde vives).")  # fmt: skip
    n = max(2, min(POLY_MAX, int(length // 10) + 1))
    poly = resample(tr, start_m, end_m, n)
    alts = [p[2] for p in poly]
    a0, a1 = next((a for a in alts if a is not None), None), next((a for a in reversed(alts) if a is not None), None)
    duplicate = _find_duplicate(session, family, poly, length)
    return {
        "sport": family,
        "polyline": poly,
        "distance_m": round(length, 1),
        "elev_gain_m": elevation_gain(alts),
        "avg_grade": round((a1 - a0) / length * 100, 1) if a0 is not None and a1 is not None else 0.0,
        "duplicate": segment_brief(duplicate) if duplicate else None,
    }


def create(session: Session, me: int, name: str, activity_id: int | None, route_id: int | None,
           start_m: float, end_m: float) -> Segment:  # fmt: skip
    """
    Crea un tramo y busca las pasadas (las propias al momento; las del resto, en segundo plano).

    Raises:
        SocialError: 409 `PROFILE_REQUIRED` / `SEGMENT_EXISTS`, 429 `SEGMENT_LIMIT`, 400 de `preview`.
    """
    social.require_profile(session, me)
    today = datetime.now(UTC) - timedelta(days=1)
    created_today = session.exec(select(func.count()).select_from(Segment).where(
        Segment.creator_id == me, Segment.created_at >= today
    )).one()  # fmt: skip
    if created_today >= DAILY_CREATE_LIMIT:
        raise SocialError(429, "SEGMENT_LIMIT", f"Como mucho {DAILY_CREATE_LIMIT} tramos al día.")
    clean = social.clean_text(name, 80)
    if len(clean) < 3:
        raise SocialError(400, "BAD_NAME", "Ponle un nombre de al menos 3 letras.")
    data = preview(session, me, activity_id, route_id, start_m, end_m)
    if data["duplicate"]:
        raise SocialError(409, "SEGMENT_EXISTS", f"Ya existe este tramo: «{data['duplicate']['name']}».")
    poly = data["polyline"]
    min_lat, max_lat, min_lon, max_lon = _bbox(poly)
    seg = Segment(creator_id=me, name=clean, sport=data["sport"], polyline=poly, distance_m=data["distance_m"],
                  elev_gain_m=data["elev_gain_m"], avg_grade=data["avg_grade"], min_lat=min_lat, max_lat=max_lat,
                  min_lon=min_lon, max_lon=max_lon)  # fmt: skip
    session.add(seg)
    session.commit()
    session.refresh(seg)
    queue_backfill(session, seg, me)
    return seg


def update_segment(session: Session, me: int, segment_id: int, name: str | None, hidden: bool | None) -> dict:
    """Quien lo creó puede renombrarlo u ocultarlo (ocultar es definitivo para el creador)."""
    seg = _active_segment(session, segment_id)
    if seg.creator_id != me:
        raise SocialError(403, "NOT_OWNER", "Solo quien creó el tramo puede cambiarlo.")
    if name is not None:
        clean = social.clean_text(name, 80)
        if len(clean) < 3:
            raise SocialError(400, "BAD_NAME", "Ponle un nombre de al menos 3 letras.")
        seg.name = clean
    if hidden:
        seg.status = "hidden"
    session.add(seg)
    session.commit()
    return segment_brief(seg)


def set_star(session: Session, me: int, segment_id: int, on: bool) -> bool:
    seg = _active_segment(session, segment_id)
    row = session.exec(select(SegmentStar).where(SegmentStar.segment_id == seg.id, SegmentStar.user_id == me)).first()
    if on and row is None:
        session.add(SegmentStar(segment_id=seg.id, user_id=me))
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
    elif not on and row is not None:
        session.delete(row)
        session.commit()
    return on


def report(session: Session, me: int, segment_id: int, reason: str) -> None:
    """Denuncia: con AUTO_HIDE_REPORTS personas distintas se oculta hasta que el admin lo revise."""
    seg = _active_segment(session, segment_id)
    session.add(SegmentReport(segment_id=seg.id, user_id=me, reason=social.clean_text(reason, 200) or "Sin motivo"))
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        return
    n = session.exec(select(func.count()).select_from(SegmentReport).where(SegmentReport.segment_id == seg.id)).one()
    if n >= AUTO_HIDE_REPORTS:
        seg.status = "hidden"
        session.add(seg)
        session.commit()


def admin_list(session: Session, status: str | None = None, limit: int = 200) -> list[dict]:
    reports = (select(SegmentReport.segment_id, func.count().label("n"))
               .group_by(SegmentReport.segment_id).subquery())  # fmt: skip
    stmt = select(Segment, reports.c.n).outerjoin(reports, reports.c.segment_id == Segment.id)
    if status:
        stmt = stmt.where(Segment.status == status)
    rows = session.exec(stmt.order_by(reports.c.n.desc().nulls_last(), Segment.id.desc()).limit(limit)).all()
    return [{**segment_brief(s), "status": s.status, "reports": n or 0, "created_at": s.created_at.isoformat()}
            for s, n in rows]  # fmt: skip


def admin_set_status(session: Session, segment_id: int, status: str) -> dict:
    seg = session.get(Segment, segment_id)
    if seg is None:
        raise SocialError(404, "NOT_FOUND", "Tramo no encontrado.")
    seg.status = status
    session.add(seg)
    if status == "active":  # revisado: se quitan las denuncias
        session.exec(delete(SegmentReport).where(SegmentReport.segment_id == seg.id))
    session.commit()
    return {**segment_brief(seg), "status": seg.status}


# ─── Recorridos populares (automáticos) ──────────────────────────────────────


def popular_segments(session: Session, now: datetime | None = None) -> int:
    """
    Cada semana: recorridos que han hecho al menos AUTO_MIN_PEOPLE personas distintas con consentimiento
    en los últimos AUTO_DAYS días se convierten en tramo (sin los AUTO_TRIM_M primeros y últimos metros).
    """
    since = (now or datetime.now(UTC)) - timedelta(days=AUTO_DAYS)
    created = 0
    for family in SPORTS:
        acts = session.exec(
            select(Activity)
            .join(SocialProfile, SocialProfile.user_id == Activity.user_id)
            .where(
                _public_effort_clause(),
                col(Activity.sport).in_(family_members(family) - INDOOR),
                Activity.source != "manual",
                Activity.start_time >= since,
                Activity.distance_m >= MIN_LEN_M + 2 * AUTO_TRIM_M,
            )  # fmt: skip
            .order_by(Activity.start_time)
        ).all()
        groups: list[tuple[Activity, list[list[float]], set[int]]] = []
        for a in acts:
            sig = signature(session, a)
            if not sig:
                continue
            for rep, rep_sig, users in groups:
                if same_route(rep_sig, rep.distance_m or 0, sig, a.distance_m or 0):
                    users.add(a.user_id)
                    break
            else:
                groups.append((a, sig, {a.user_id}))
        session.commit()
        for rep, _, users in groups:
            if len(users) >= AUTO_MIN_PEOPLE and _create_auto(session, rep, family):
                created += 1
    return created


def _create_auto(session: Session, rep: Activity, family: str) -> bool:
    tr = load_track(session, rep.id)
    if len(tr.pts) < 2:
        return False
    start_m, end_m = AUTO_TRIM_M, min(tr.cum[-1] - AUTO_TRIM_M, AUTO_TRIM_M + MAX_LEN_M)
    length = end_m - start_m
    if length < MIN_LEN_M:
        return False
    poly = resample(tr, start_m, end_m, max(2, min(POLY_MAX, int(length // 10) + 1)))
    if _find_duplicate(session, family, poly, length):
        return False
    alts = [p[2] for p in poly]
    a0, a1 = next((a for a in alts if a is not None), None), next((a for a in reversed(alts) if a is not None), None)
    min_lat, max_lat, min_lon, max_lon = _bbox(poly)
    seg = Segment(
        creator_id=None, name=f"Recorrido popular de {num(length / 1000, 1)} km", sport=family, polyline=poly,
        distance_m=round(length, 1), elev_gain_m=elevation_gain(alts),
        avg_grade=round((a1 - a0) / length * 100, 1) if a0 is not None and a1 is not None else 0.0,
        min_lat=min_lat, max_lat=max_lat, min_lon=min_lon, max_lon=max_lon, source="auto",
    )  # fmt: skip
    session.add(seg)
    session.commit()
    session.refresh(seg)
    backfill_segment(session, seg)
    return True
