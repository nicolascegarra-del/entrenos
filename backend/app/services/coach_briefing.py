"""
Diagnóstico del entrenador: lo que un buen entrenador miraría antes de abrir la boca, ya calculado.

`briefing()` resume en un diccionario la recuperación (semáforo), la carga, el reparto de intensidad, la
variedad de estímulos, la progresión, el cumplimiento, el objetivo, las señales destacadas y los datos que
faltan. `format_briefing()` lo convierte en el bloque «DIAGNÓSTICO DEL ENTRENADOR» que va siempre en el
contexto del modelo, para que razone sobre cifras ya interpretadas en vez de calcularlas (mal) él.

`cached_briefing()` lo guarda 10 minutos en Redis por usuario; `invalidate()` lo borra al sincronizar.
"""

import contextlib
import hashlib
import json
import logging
import statistics
from datetime import date, timedelta

import redis
from sqlmodel import Session, col, select

from app.core.config import get_settings
from app.models import Activity, ActivityFeedback, DailyMetric, HealthTag, PlannedSession, RaceGoal
from app.services import progress as prog
from app.services.es_format import num
from app.services.insights import acwr_series, intensity_split
from app.services.plan_steps import local_day, sport_family

logger = logging.getLogger(__name__)

CACHE_SECONDS = 600
SLEEP_NEED_S = 7.5 * 3600
RECOVERY_KEYS = {  # clave → (etiqueta, ¿más es mejor?)
    "hrv_last_night": ("HRV", True),
    "resting_hr": ("FC en reposo", False),
    "sleep_seconds": ("sueño", True),
    "stress_avg": ("estrés", False),
    "body_battery_max": ("Body Battery", True),
    "readiness_score": ("preparación", True),
}
# Reparto objetivo de intensidad (baja / moderada / alta, %) según la fase.
TARGET_SPLIT = {
    "base": (80, 15, 5),
    "desarrollo": (78, 12, 10),
    "pico": (80, 5, 15),
    "afinado": (80, 10, 10),
    "sin objetivo": (80, 10, 10),
}
STIMULI = {  # estímulo → (texto si falta, días sin hacerlo para avisar)
    "long": ("tirada larga", 14),
    "threshold": ("trabajo de umbral", 21),
    "intervals": ("series de VO2max", 28),
    "hills": ("cuestas", 35),
    "strength": ("fuerza", 21),
}
KIND_LABELS = {"easy": "rodaje", "long": "tirada larga", "threshold": "umbral", "intervals": "series",
               "hills": "cuestas", "strength": "fuerza", "race": "carrera", "test": "test",
               "other": "otro"}  # fmt: skip
ILLNESS_WORDS = ("enferm", "sick", "fiebre", "resfriado", "gripe", "illness")
ALCOHOL_WORDS = ("alcohol",)


# ─── Utilidades puras ────────────────────────────────────────────────────────


def _mean(values: list[float]) -> float | None:
    return statistics.fmean(values) if values else None


def baseline(values: list[float], last: float | None) -> dict | None:
    """Último valor frente a su media de 7 y 60 días: desviación (%) y z-score (con 60 días)."""
    if last is None or len(values) < 5:
        return None
    m60 = statistics.fmean(values)
    sd = statistics.pstdev(values) if len(values) > 1 else 0.0
    recent = values[-7:]
    return {
        "ultimo": round(last, 1),
        "media_7d": round(statistics.fmean(recent), 1),
        "media_60d": round(m60, 1),
        "desviacion_pct": round((last - m60) / m60 * 100, 1) if m60 else None,
        "z": round((last - m60) / sd, 2) if sd > 0 else 0.0,
    }


def classify(activity: Activity, kind: str | None = None) -> str:
    """Tipo de sesión: el del plan si lo hay; si no, deducido del deporte, la duración, el desnivel y las zonas."""
    family = sport_family(activity.sport)
    if family == "strength":
        return "strength"
    if activity.is_race:
        return "race"
    if kind:
        return {"intervals": "intervals", "threshold": "threshold", "long": "long", "easy": "easy",
                "recovery": "easy", "tempo": "threshold", "hills": "hills", "test": "test"}.get(kind, kind)  # fmt: skip
    if family not in ("running", "cycling"):
        return "other"
    z = [activity.metrics.get(f"hr_zone_{i}_s") or 0.0 for i in range(1, 6)]
    total = sum(z) or 0.0
    minutes = activity.duration_s / 60
    climbing = bool(activity.distance_m and activity.elevation_gain_m) and (
        activity.elevation_gain_m / (activity.distance_m / 1000) >= 25
    )
    if family == "running" and climbing and total and (z[3] + z[4]) / total >= 0.1:
        return "hills"
    if total:
        high, mid = (z[3] + z[4]) / total, (z[2] + z[3]) / total
        if high >= 0.12 and minutes < 100:
            return "intervals"
        if mid >= 0.3 and minutes < 120:
            return "threshold"
    if minutes >= (90 if family == "running" else 180):
        return "long"
    return "easy"


def phase_for(days_left: int, distance_m: float) -> str:
    """Fase deducida por las semanas que faltan (el afinado depende de la distancia)."""
    weeks = days_left / 7
    taper = 1 if distance_m <= 10_000 else 2
    if weeks <= taper:
        return "afinado"
    if weeks <= taper + 4:
        return "pico"
    if weeks <= 12:
        return "desarrollo"
    return "base"


def foster(loads: list[float]) -> tuple[float | None, float | None]:
    """Monotonía (media / desviación de la carga diaria de 7 días) y strain (carga semanal × monotonía)."""
    if len(loads) < 7 or sum(loads) == 0:
        return None, None
    sd = statistics.pstdev(loads)
    monotony = statistics.fmean(loads) / sd if sd > 0 else 10.0
    return round(min(monotony, 10.0), 2), round(sum(loads) * min(monotony, 10.0))


def light(recovery: dict, load: dict, tags: list[str], rest_mode: bool) -> tuple[str, list[str]]:
    """Semáforo de recuperación: suma puntos por cada señal y explica por qué."""
    points, why = 0, []

    def add(p: int, text: str) -> None:
        nonlocal points
        points += p
        why.append(text)

    hrv = recovery.get("hrv_last_night")
    if hrv and hrv["z"] <= -1.5:
        add(2, f"HRV {num(hrv['ultimo'], 0)} ms, un {num(abs(hrv['desviacion_pct']), 0)} % bajo tu media")
    elif hrv and hrv["z"] <= -1:
        add(1, f"HRV algo baja ({num(hrv['desviacion_pct'], 0)} %)")
    rhr = recovery.get("resting_hr")
    if rhr and rhr["z"] >= 1.5:
        add(2, f"FC en reposo {num(rhr['ultimo'], 0)} ppm, {num(rhr['ultimo'] - rhr['media_60d'], 0)} por encima")
    elif rhr and rhr["z"] >= 1:
        add(1, "FC en reposo algo alta")
    sleep = recovery.get("sleep_seconds")
    if sleep and sleep["ultimo"] < 5 * 3600:
        add(2, f"solo {_hours(sleep['ultimo'])} de sueño")
    elif sleep and sleep["ultimo"] < 6 * 3600:
        add(1, f"{_hours(sleep['ultimo'])} de sueño")
    ready = recovery.get("readiness_score")
    if ready and ready["ultimo"] < 60:
        add(2, f"preparación de Oura {num(ready['ultimo'], 0)}")
    elif ready and ready["ultimo"] < 70:
        add(1, f"preparación de Oura {num(ready['ultimo'], 0)}")
    if (recovery.get("deuda_sueno_7d_h") or 0) >= 5:
        add(1, f"deuda de sueño de {num(recovery['deuda_sueno_7d_h'], 1)} h en 7 días")
    if any(any(w in t.lower() for w in ILLNESS_WORDS) for t in tags):
        add(3, "etiqueta de enfermedad")
    elif any(any(w in t.lower() for w in ALCOHOL_WORDS) for t in tags):
        add(1, "etiqueta de alcohol")
    if (load.get("frescura") or 0) < -30:
        add(2, f"frescura {num(load['frescura'], 0)} (sobrecarga)")
    if (load.get("acwr") or 0) > 1.5:
        add(1, f"ACWR {num(load['acwr'], 2)}")
    if rest_mode:
        add(3, "modo descanso activo")
    return ("rojo" if points >= 4 else "ámbar" if points >= 2 else "verde"), why


def _hours(seconds: float) -> str:
    h, m = divmod(round(seconds / 60), 60)
    return f"{h} h {m:02d}"


def _clock(seconds: float | None) -> str:
    if seconds is None:
        return "—"
    s = round(seconds)
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"


# ─── Diagnóstico ─────────────────────────────────────────────────────────────


def _recovery(session: Session, user_id: int, today: date) -> dict:
    rows = session.exec(
        select(DailyMetric)
        .where(DailyMetric.user_id == user_id, DailyMetric.day >= today - timedelta(days=60), DailyMetric.day <= today)
        .order_by(col(DailyMetric.day))
    ).all()
    out: dict = {}
    for key in RECOVERY_KEYS:
        values = [(r.day, float(r.metrics[key])) for r in rows if r.metrics.get(key) is not None]
        last = values[-1] if values and (today - values[-1][0]).days <= 1 else None
        b = baseline([v for _, v in values], last[1] if last else None)
        if b:
            out[key] = b
    sleeps = [float(r.metrics["sleep_seconds"]) for r in rows if r.day > today - timedelta(days=7)
              and r.metrics.get("sleep_seconds")]  # fmt: skip
    if len(sleeps) >= 4:
        out["deuda_sueno_7d_h"] = round(sum(max(0.0, SLEEP_NEED_S - s) for s in sleeps) / 3600, 1)
    return out


def _load(per_day: dict[date, float], today: date) -> dict:
    if not per_day:
        return {}
    series = prog.fitness_series(per_day, today - timedelta(days=14), today)
    now, before = series[-1], series[0]
    acwr = acwr_series(per_day, today, today)
    last7 = [per_day.get(today - timedelta(days=i), 0.0) for i in range(1, 8)]
    prev28 = sum(per_day.get(today - timedelta(days=i), 0.0) for i in range(8, 36)) / 4
    monotony, strain = foster(last7)
    return {
        "forma_fisica": now["ctl"],
        "fatiga": now["atl"],
        "frescura": now["tsb"],
        "forma_fisica_hace_14d": before["ctl"],
        "tendencia_forma": "sube"
        if now["ctl"] - before["ctl"] > 2
        else "baja"
        if before["ctl"] - now["ctl"] > 2
        else "estable",  # fmt: skip
        "acwr": acwr[-1]["acwr"] if acwr else None,
        "carga_7d": round(sum(last7)),
        "media_semanal_4s": round(prev28),
        "subida_semanal_pct": round((sum(last7) - prev28) / prev28 * 100) if prev28 > 0 else None,
        "monotonia": monotony,
        "strain": strain,
    }


def _intensity(activities: list[Activity], today: date, phase: str) -> dict | None:
    recent = [a for a in activities if local_day(a.start_time, a.timezone) > today - timedelta(days=28)]
    split = intensity_split(recent)
    total = sum(split.values())
    if total < 3600:
        return None
    pct = {k: round(v / total * 100) for k, v in split.items()}
    target = TARGET_SPLIT[phase]
    return {
        "baja_pct": pct["low"],
        "moderada_pct": pct["moderate"],
        "alta_pct": pct["high"],
        "objetivo": f"{target[0]}/{target[1]}/{target[2]}",
        "horas_con_zonas": round(total / 3600, 1),
        "desvio": "demasiado en zona media"
        if pct["moderate"] > target[1] + 10
        else "poca intensidad alta"
        if pct["high"] < target[2] - 5 and phase in ("pico", "desarrollo")
        else "demasiada intensidad"
        if pct["low"] < target[0] - 10
        else None,  # fmt: skip
    }


def _variety(session: Session, user_id: int, activities: list[Activity], today: date) -> dict:
    since = today - timedelta(days=60)
    recent = [a for a in activities if local_day(a.start_time, a.timezone) > since]
    planned_kind = dict(
        session.exec(
            select(PlannedSession.activity_id, PlannedSession.session_kind).where(
                PlannedSession.user_id == user_id,
                col(PlannedSession.activity_id).is_not(None),
                PlannedSession.day > since,
            )
        ).all()
    )
    last_seen: dict[str, date] = {}
    kinds_21: dict[str, int] = {}
    for a in recent:
        kind = classify(a, planned_kind.get(a.id))
        day = local_day(a.start_time, a.timezone)
        last_seen[kind] = max(last_seen.get(kind, day), day)
        if day > today - timedelta(days=21):
            kinds_21[KIND_LABELS.get(kind, kind)] = kinds_21.get(KIND_LABELS.get(kind, kind), 0) + 1
    runs = any(sport_family(a.sport) == "running" for a in recent)
    missing, kinds = [], []
    for kind, (label, days) in STIMULI.items():
        if kind != "strength" and not runs:
            continue
        seen = last_seen.get(kind) or (last_seen.get("race") if kind in ("intervals", "threshold") else None)
        gap = (today - seen).days if seen else None
        if gap is None or gap > days:
            missing.append(f"sin {label} " + (f"en {gap // 7} semanas" if gap else "en 2 meses"))
            kinds.append(kind)
    return {"sesiones_21d": kinds_21, "estimulos_que_faltan": missing, "tipos_que_faltan": kinds}


def _progression(session: Session, user_id: int, activities: list[Activity], today: date) -> dict:
    from app.services.ai_tools import _channels
    from app.services.insights import decoupling_pct
    from app.services.race_models import vdot

    def window(a: Activity, start: int, end: int) -> bool:
        return today - timedelta(days=end) < local_day(a.start_time, a.timezone) <= today - timedelta(days=start)

    out: dict = {}
    eff_now = _mean([e for a in activities if window(a, 0, 28) and (e := prog.efficiency(a))])
    eff_before = _mean([e for a in activities if window(a, 28, 56) and (e := prog.efficiency(a))])
    if eff_now and eff_before:
        out["eficiencia_cambio_pct"] = round((eff_now - eff_before) / eff_before * 100, 1)
    pc_now = _mean([a.metrics["performance_condition"] for a in activities
                    if window(a, 0, 28) and a.metrics.get("performance_condition") is not None])  # fmt: skip
    if pc_now is not None:
        out["condicion_rendimiento_media"] = round(pc_now, 1)

    def best_vdot(start: int, end: int) -> float | None:
        values = [vdot(d, a.metrics[k]) for a in activities if window(a, start, end)
                  for k, d in (("best_5k", 5000), ("best_10k", 10000), ("best_half", 21097.5))
                  if a.metrics.get(k)]  # fmt: skip
        return round(max(values), 1) if values else None

    out["nivel_carrera_60d"], out["nivel_carrera_60_120d"] = best_vdot(0, 60), best_vdot(60, 120)
    longs = [a for a in reversed(activities) if sport_family(a.sport) == "running" and a.duration_s >= 75 * 60
             and window(a, 0, 42) and a.avg_hr][:3]  # fmt: skip
    decs = []
    for a in longs:
        dec = decoupling_pct(_channels(session, a.id, ["time", "speed", "hr"]))
        if dec is not None:
            decs.append({"dia": local_day(a.start_time, a.timezone).strftime("%d/%m"), "desacople_pct": dec})
    if decs:
        out["desacople_tiradas_largas"] = decs
    marks = []
    for r in prog.records(activities):
        best = r["best"]
        if best and (today - best["day"]).days <= 30:
            marks.append(f"{r['label']} {_clock(best['time_s'])} ({best['day'].strftime('%d/%m')})")
    if marks:
        out["marcas_recientes"] = marks
    return {k: v for k, v in out.items() if v is not None}


def _compliance(session: Session, user_id: int, activities: list[Activity], today: date) -> dict:
    planned = session.exec(
        select(PlannedSession).where(
            PlannedSession.user_id == user_id,
            PlannedSession.day >= today - timedelta(days=14),
            PlannedSession.day < today,
        )
    ).all()
    out: dict = {}
    if planned:
        scores = [p.compliance_score for p in planned if p.compliance_score is not None]
        out["planificadas_14d"] = len(planned)
        out["hechas_14d"] = sum(1 for p in planned if p.activity_id)
        out["saltadas_14d"] = sum(1 for p in planned if not p.activity_id)
        out["cumplimiento_medio_pct"] = round(statistics.fmean(scores)) if scores else None
    ids = [a.id for a in activities if local_day(a.start_time, a.timezone) > today - timedelta(days=28)]
    if ids:
        fb = session.exec(select(ActivityFeedback).where(col(ActivityFeedback.activity_id).in_(ids))).all()
        days = {a.id: local_day(a.start_time, a.timezone) for a in activities}
        cut = today - timedelta(days=14)
        recent = [f.rpe for f in fb if f.rpe and days[f.activity_id] > cut]
        older = [f.rpe for f in fb if f.rpe and days[f.activity_id] <= cut]
        if recent:
            out["rpe_media_14d"] = round(statistics.fmean(recent), 1)
        if recent and older:
            out["rpe_tendencia"] = round(statistics.fmean(recent) - statistics.fmean(older), 1)
    return {k: v for k, v in out.items() if v is not None}


def _goal(session: Session, user_id: int, today: date, level: float | None) -> dict | None:
    from app.services.race_models import time_for_vdot

    goal = session.exec(
        select(RaceGoal)
        .where(RaceGoal.user_id == user_id, RaceGoal.race_date >= today, col(RaceGoal.result_time_s).is_(None))
        .order_by(col(RaceGoal.race_date))
    ).first()
    if goal is None:
        return None
    days = (goal.race_date - today).days
    out = {
        "nombre": goal.name,
        "distancia_km": round(goal.distance_m / 1000, 2),
        "fecha": goal.race_date.isoformat(),
        "dias": days,
        "fase": phase_for(days, goal.distance_m),
    }
    if goal.target_time_s:
        out["objetivo"] = _clock(goal.target_time_s)
    if level:
        forecast = time_for_vdot(goal.distance_m, level)
        out["prevision_por_nivel"] = _clock(forecast)
        if goal.target_time_s:
            gap = (forecast - goal.target_time_s) / goal.target_time_s * 100
            out["llega"] = "sí" if gap <= 0 else "justo" if gap <= 2 else "no por ahora"
    return out


def _signals(d: dict) -> list[dict]:
    """3–6 frases con cifras, ordenadas por severidad (alta, media, baja)."""
    s: list[tuple[int, str]] = []
    rec, load = d["recuperacion"], d["carga"]
    if rec["semaforo"] != "verde":
        s.append(
            (2 if rec["semaforo"] == "rojo" else 1, f"Recuperación en {rec['semaforo']}: {'; '.join(rec['motivos'])}.")
        )
    if load.get("acwr") and load["acwr"] > 1.3:
        s.append((2 if load["acwr"] > 1.5 else 1, f"Carga reciente {num(load['acwr'], 2)} veces la habitual (ACWR)."))
    elif load.get("acwr") and load["acwr"] < 0.8:
        s.append((0, f"Entrena menos de lo habitual (ACWR {num(load['acwr'], 2)})."))
    if (load.get("subida_semanal_pct") or 0) > 20:
        s.append((1, f"La carga de los últimos 7 días sube un {load['subida_semanal_pct']} % sobre su media."))
    if (load.get("monotonia") or 0) > 2:
        s.append((1, f"Monotonía alta ({num(load['monotonia'], 1)}): días muy parecidos, poca alternancia duro-suave."))
    if load.get("tendencia_forma") == "baja":
        s.append(
            (
                0,
                f"La forma física baja de {num(load['forma_fisica_hace_14d'], 0)} a {num(load['forma_fisica'], 0)} "
                "en 14 días.",
            )
        )
    it = d.get("intensidad")
    if it and it.get("desvio"):
        s.append((1, f"Intensidad {it['baja_pct']}/{it['moderada_pct']}/{it['alta_pct']} frente a {it['objetivo']}: "
                     f"{it['desvio']}."))  # fmt: skip
    for gap in d["variedad"]["estimulos_que_faltan"][:2]:
        s.append((0, f"Variedad: {gap}."))
    pr = d["progresion"]
    if (pr.get("eficiencia_cambio_pct") or 0) >= 3:
        s.append((0, f"Eficiencia aeróbica +{num(pr['eficiencia_cambio_pct'], 1)} % en 4 semanas."))
    elif (pr.get("eficiencia_cambio_pct") or 0) <= -3:
        s.append((1, f"Eficiencia aeróbica {num(pr['eficiencia_cambio_pct'], 1)} % en 4 semanas."))
    for dec in pr.get("desacople_tiradas_largas", [])[:1]:
        if dec["desacople_pct"] > 8:
            s.append((1, f"Desacople del {num(dec['desacople_pct'], 1)} % en la tirada del {dec['dia']}: falta base."))
    co = d["cumplimiento"]
    if (co.get("saltadas_14d") or 0) >= 2:
        s.append((1, f"{co['saltadas_14d']} sesiones saltadas en 14 días."))
    if (co.get("rpe_tendencia") or 0) >= 1:
        s.append((1, f"Las sensaciones empeoran: RPE +{num(co['rpe_tendencia'], 1)} en 2 semanas."))
    g = d.get("objetivo")
    if g and g.get("llega") == "no por ahora":
        s.append((1, f"Para {g['nombre']} ({g['dias']} días) su nivel da {g['prevision_por_nivel']} frente a "
                     f"{g['objetivo']}."))  # fmt: skip
    s.sort(key=lambda x: -x[0])
    sev = {2: "alta", 1: "media", 0: "baja"}
    return [{"severidad": sev[p], "texto": t} for p, t in s[:6]]


def briefing(session: Session, user_id: int, today: date | None = None) -> dict:
    """
    Diagnóstico completo del atleta para el entrenador.

    Returns:
        Diccionario con `recuperacion`, `carga`, `intensidad`, `variedad`, `progresion`, `cumplimiento`,
        `objetivo`, `senales` y `faltan` (secciones vacías si no hay datos).
    """
    from app.services.health_views import active_rest_period

    today = today or date.today()
    activities = prog.user_activities(session, user_id)
    thresholds = prog.user_thresholds(session, user_id)
    per_day, _ = prog.loads_by_day(activities, thresholds, prog.user_rpes(session, user_id))
    recovery = _recovery(session, user_id, today)
    load = _load(per_day, today)
    tags = [t.label for t in session.exec(
        select(HealthTag).where(HealthTag.user_id == user_id, HealthTag.day >= today - timedelta(days=2))
    ).all()]  # fmt: skip
    rest = active_rest_period(session, user_id, today) is not None
    status, why = light(recovery, load, tags, rest)
    progression = _progression(session, user_id, activities, today)
    goal = _goal(session, user_id, today, progression.get("nivel_carrera_60d"))
    phase = goal["fase"] if goal else "sin objetivo"
    data = {
        "recuperacion": recovery | {"semaforo": status, "motivos": why, "etiquetas": tags, "modo_descanso": rest},
        "carga": load,
        "intensidad": _intensity(activities, today, phase),
        "variedad": _variety(session, user_id, activities, today),
        "progresion": progression,
        "cumplimiento": _compliance(session, user_id, activities, today),
        "objetivo": goal,
    }
    data["senales"] = _signals(data)
    missing = []
    if "hrv_last_night" not in recovery:
        missing.append("sin HRV reciente")
    if "sleep_seconds" not in recovery:
        missing.append("sin datos de sueño")
    if not thresholds.lthr or not any(a.metrics.get("lthr") for a in activities[-50:]):
        missing.append("FC umbral estimada (sin test ni dato del reloj)")
    if data["intensidad"] is None:
        missing.append("sin tiempo en zonas de FC en 4 semanas")
    if goal is None:
        missing.append("sin carrera objetivo")
    if not activities:
        missing.append("sin actividades sincronizadas")
    data["faltan"] = missing
    return data


def format_briefing(d: dict) -> str:
    """Bloque de texto compacto para el modelo."""
    lines = ["DIAGNÓSTICO DEL ENTRENADOR (calculado por la app; úsalo, no lo recalcules ni lo recites entero):"]
    rec = d["recuperacion"]
    parts = []
    for key, (label, _) in RECOVERY_KEYS.items():
        b = rec.get(key)
        if not b:
            continue
        value = _hours(b["ultimo"]) if key == "sleep_seconds" else num(b["ultimo"], 0)
        base = _hours(b["media_60d"]) if key == "sleep_seconds" else num(b["media_60d"], 0)
        parts.append(f"{label} {value} (media 60 d {base}, z {num(b['z'], 1)})")
    lines.append(f"- Recuperación hoy: SEMÁFORO {rec['semaforo'].upper()}"
                 + (f" — {'; '.join(rec['motivos'])}" if rec["motivos"] else ""))  # fmt: skip
    if parts:
        lines.append("  · " + "; ".join(parts))
    if rec.get("deuda_sueno_7d_h") is not None:
        lines.append(f"  · Deuda de sueño 7 d: {num(rec['deuda_sueno_7d_h'], 1)} h")
    if rec.get("etiquetas"):
        lines.append(f"  · Etiquetas recientes: {', '.join(rec['etiquetas'])}")
    c = d["carga"]
    if c:
        lines.append(
            f"- Carga: forma física {num(c['forma_fisica'], 0)} ({c['tendencia_forma']}; hace 14 d "
            f"{num(c['forma_fisica_hace_14d'], 0)}), fatiga {num(c['fatiga'], 0)}, frescura {num(c['frescura'], 0)}, "
            f"ACWR {num(c['acwr'], 2) if c.get('acwr') else '—'}, carga 7 d {c['carga_7d']} frente a "
            f"{c['media_semanal_4s']} de media"
            + (f" ({c['subida_semanal_pct']:+d} %)" if c.get("subida_semanal_pct") is not None else "")
            + (f", monotonía {num(c['monotonia'], 1)}, strain {c['strain']}" if c.get("monotonia") else "")
        )
    it = d.get("intensidad")
    if it:
        split = f"{it['baja_pct']}/{it['moderada_pct']}/{it['alta_pct']} %"
        lines.append(f"- Intensidad 4 semanas (Z1-2/Z3/Z4-5): {split} frente a {it['objetivo']} de su fase"
                     + (f" → {it['desvio']}" if it.get("desvio") else ""))  # fmt: skip
    v = d["variedad"]
    if v["sesiones_21d"]:
        lines.append("- Sesiones 21 d: " + ", ".join(f"{k} {n}" for k, n in v["sesiones_21d"].items()))
    if v["estimulos_que_faltan"]:
        lines.append("- Estímulos que faltan: " + "; ".join(v["estimulos_que_faltan"]))
    p = d["progresion"]
    if p:
        bits = []
        if p.get("eficiencia_cambio_pct") is not None:
            bits.append(f"eficiencia {p['eficiencia_cambio_pct']:+.1f} % (4 sem.)".replace(".", ","))
        if p.get("condicion_rendimiento_media") is not None:
            bits.append(f"condición de rendimiento media {num(p['condicion_rendimiento_media'], 1)}")
        if p.get("nivel_carrera_60d"):
            prev = p.get("nivel_carrera_60_120d")
            bits.append(f"nivel de carrera (VDOT) {num(p['nivel_carrera_60d'], 1)}"
                        + (f" (antes {num(prev, 1)})" if prev else ""))  # fmt: skip
        for dec in p.get("desacople_tiradas_largas", []):
            bits.append(f"desacople {num(dec['desacople_pct'], 1)} % el {dec['dia']}")
        if p.get("marcas_recientes"):
            bits.append("marcas recientes: " + ", ".join(p["marcas_recientes"]))
        lines.append("- Progresión: " + "; ".join(bits))
    co = d["cumplimiento"]
    if co:
        bits = []
        if co.get("planificadas_14d"):
            bits.append(f"{co['hechas_14d']}/{co['planificadas_14d']} sesiones hechas en 14 d"
                        + (f", cumplimiento medio {co['cumplimiento_medio_pct']} %"
                           if co.get("cumplimiento_medio_pct") is not None else ""))  # fmt: skip
        if co.get("rpe_media_14d") is not None:
            bits.append(f"RPE media {num(co['rpe_media_14d'], 1)}"
                        + (f" ({co['rpe_tendencia']:+.1f} frente a antes)".replace(".", ",")
                           if co.get("rpe_tendencia") is not None else ""))  # fmt: skip
        lines.append("- Cumplimiento y sensaciones: " + "; ".join(bits))
    g = d.get("objetivo")
    if g:
        lines.append(f"- Objetivo: {g['nombre']} ({num(g['distancia_km'], 1)} km) en {g['dias']} días, fase {g['fase']}"
                     + (f", objetivo {g['objetivo']}" if g.get("objetivo") else "")
                     + (f", su nivel actual da {g['prevision_por_nivel']}" if g.get("prevision_por_nivel") else "")
                     + (f" (¿llega? {g['llega']})" if g.get("llega") else ""))  # fmt: skip
    else:
        lines.append("- Objetivo: ninguna carrera apuntada.")
    if d["senales"]:
        lines.append("- Señales destacadas:")
        lines += [f"  · [{s['severidad']}] {s['texto']}" for s in d["senales"]]
    if d["faltan"]:
        lines.append("- Datos que faltan (dilo si influye, no lo inventes): " + "; ".join(d["faltan"]))
    return "\n".join(lines)


# ─── Caché ───────────────────────────────────────────────────────────────────


def _key(user_id: int, today: date) -> str:
    db = hashlib.sha256(get_settings().database_url.encode()).hexdigest()[:12]
    return f"coach-briefing:{db}:{user_id}:{today.isoformat()}"


def _redis() -> redis.Redis | None:
    if get_settings().app_env == "test":
        return None
    try:
        return redis.Redis.from_url(get_settings().redis_url, socket_timeout=2, decode_responses=True)
    except redis.RedisError:
        return None


def cached_briefing(session: Session, user_id: int, today: date | None = None) -> dict:
    """`briefing()` con 10 minutos de caché en Redis (si Redis no responde, se calcula sin más)."""
    today = today or date.today()
    cache = _redis()
    if cache is not None:
        with contextlib.suppress(redis.RedisError, ValueError):
            raw = cache.get(_key(user_id, today))
            if raw:
                return json.loads(raw)
    data = briefing(session, user_id, today)
    if cache is not None:
        with contextlib.suppress(redis.RedisError, TypeError):
            cache.setex(_key(user_id, today), CACHE_SECONDS, json.dumps(data, default=str))
    return data


def invalidate(user_id: int) -> None:
    """Borra el diagnóstico guardado (tras sincronizar o importar una actividad)."""
    cache = _redis()
    if cache is not None:
        with contextlib.suppress(redis.RedisError):
            cache.delete(_key(user_id, date.today()))
