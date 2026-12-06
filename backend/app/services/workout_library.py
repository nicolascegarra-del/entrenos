"""
Biblioteca de sesiones del entrenador: plantillas de carrera, bici y fuerza con variantes.

Cada plantilla sabe para qué sirve (sistema energético), en qué fases encaja, qué nivel pide, cuánto
estrés supone y con qué lesiones no conviene. Un generador construye los bloques con los ritmos, la FC
umbral o el FTP de la persona y los ajusta al presupuesto de la sesión (km en carrera, minutos en bici
y fuerza). `choose` reparte la variedad: no repite la misma variante dura en 14 días, alterna plantillas
de las últimas 3 semanas y da prioridad al estímulo que falta y a lo que le gusta a la persona.

Fuentes: Daniels' Running Formula (ritmos E/M/T/I/R), Billat 2001 (30/30), Seiler 2010 (80/20),
Coggan y Allen (zonas de potencia), Alfredson 1998 (excéntricos de Aquiles), Lauersen 2014 (fuerza
como prevención).
"""

import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta

ALL_PHASES = ("base", "build", "peak", "taper")
PHASE_ALIASES = {"desarrollo": "build", "construccion": "build", "construcción": "build", "pico": "peak",
                 "afinado": "taper", "afinamiento": "taper"}  # fmt: skip
STRICT_DAYS = 14  # una variante de estrés ≥ 3 no se repite en este plazo
RECENT_DAYS = 21  # las plantillas usadas en este plazo pierden prioridad
WARM_KM, COOL_KM = 1.5, 1.0
BIKE_WARM_S, BIKE_COOL_S = 900, 600

# Estímulo que falta en el diagnóstico → lo que lo cubre (tipo, sistema o etiqueta de la plantilla).
MISSING_TOKENS = {"long": "long", "threshold": "umbral", "intervals": "vo2max", "hills": "cuestas",
                  "strength": "fuerza"}  # fmt: skip

SYSTEM_LABEL = {
    "recuperacion": "Recuperación",
    "aerobico": "Aeróbico",
    "umbral": "Umbral",
    "vo2max": "VO2max",
    "anaerobico": "Anaeróbico",
    "neuromuscular": "Neuromuscular",
    "especifico": "Específico de carrera",
    "fuerza": "Fuerza",
    "tecnica": "Técnica",
    "movilidad": "Movilidad",
}

# Zonas de potencia (fracción del FTP) y de FC (fracción de la FC umbral) para la bici.
POWER = {"z1": (0.40, 0.55), "z2": (0.56, 0.75), "tempo": (0.76, 0.87), "ss": (0.88, 0.93),
         "threshold": (0.95, 1.02), "over": (1.03, 1.08), "vo2": (1.06, 1.20), "anaerobic": (1.21, 1.50),
         "sprint": (1.50, 3.00)}  # fmt: skip
HR = {"z1": (0.60, 0.80), "z2": (0.81, 0.89), "tempo": (0.90, 0.93), "ss": (0.93, 0.97),
      "threshold": (0.98, 1.02), "over": (1.00, 1.04), "vo2": (1.03, 1.06)}  # fmt: skip


@dataclass
class Block:
    """Bloque de una sesión; los rangos van de rápido a lento (ritmo) o de menos a más (FC, W, rpm)."""

    kind: str  # warmup | steady | interval | recovery | cooldown
    distance_m: float | None = None
    duration_s: float | None = None
    repeat: int = 1
    pace: tuple[float, float] | None = None
    recovery_duration_s: float | None = None
    recovery_distance_m: float | None = None
    hr: tuple[float, float] | None = None
    power: tuple[float, float] | None = None
    cadence: tuple[float, float] | None = None
    label: str = ""

    def target(self) -> tuple[str, tuple[float, float]] | None:
        for metric in ("pace", "power", "hr", "cadence"):
            value = getattr(self, metric)
            if value:
                return metric, value
        return None


@dataclass(frozen=True)
class Athlete:
    """Lo que la biblioteca necesita de la persona para calcular las sesiones."""

    paces: dict[str, tuple[int, int]]  # Daniels: easy, marathon, threshold, interval, repetition (s/km)
    race_pace_s_km: float | None = None
    race_distance_m: float | None = None
    lthr: float | None = None
    ftp: float | None = None
    level: int = 2  # 1 principiante · 2 intermedio · 3 avanzado
    injuries: frozenset[str] = frozenset()
    likes: frozenset[str] = frozenset()
    dislikes: frozenset[str] = frozenset()


@dataclass
class Built:
    blocks: list[Block]
    km: float | None = None
    minutes: float | None = None
    exercises: list[dict] = field(default_factory=list)


@dataclass(frozen=True)
class Template:
    key: str
    sport: str  # running | cycling | strength
    kind: str  # tipo de sesión (easy, long, threshold, intervals, race_pace, …)
    system: str
    name: str
    goal: str
    how: str
    builder: Callable[["Athlete", dict, float, str | None], Built]
    variants: tuple[dict, ...] = ({},)
    phases: tuple[str, ...] = ALL_PHASES
    min_level: int = 1
    stress: int = 2  # 1 muy suave … 5 muy dura
    avoid: tuple[str, ...] = ()  # lesiones con las que no conviene
    tags: tuple[str, ...] = ()  # para los gustos de la persona
    min_race_m: float = 0  # solo si la carrera objetivo es al menos así de larga


@dataclass
class Prescription:
    """Una variante de plantilla ya calculada para la persona."""

    key: str  # «plantilla:variante»
    template: Template
    title: str
    blocks: list[Block]
    km: float | None
    minutes: float | None
    exercises: list[dict]

    @property
    def notes(self) -> str:
        lines = [self.template.goal, self.template.how]
        lines += [exercise_line(e) for e in self.exercises]
        return "\n".join(line for line in lines if line)

    def fits(self, budget: float) -> bool:
        if self.template.sport == "running":
            return (self.km or 0) <= budget + 0.3
        return (self.minutes or 0) <= budget + 5


# ─── Ayudas ──────────────────────────────────────────────────────────────────


def _mid(r: tuple[float, float]) -> float:
    return (r[0] + r[1]) / 2


def _pace(a: Athlete, name: str | None) -> tuple[float, float] | None:
    """Ritmo por nombre: los de Daniels y algunos derivados (regenerativo, subumbral, carrera, por encima)."""
    if name is None:
        return None
    t = a.paces["threshold"]
    if name == "recovery":
        slow = a.paces["easy"][1]
        return (slow, slow + 20)
    if name == "race":
        rp = a.race_pace_s_km or _mid(a.paces["marathon"])
        return (round(rp - 5), round(rp + 5))
    if name == "threshold_low":
        return (t[1], t[1] + 8)
    if name == "over":
        return (t[0] - 8, t[0] - 2)
    return a.paces[name]


def _zone(a: Athlete, zone: str) -> dict:
    """Objetivo de bici: potencia si hay FTP; si no, FC (si hay umbral y la zona tiene sentido por pulso)."""
    if a.ftp and zone in POWER:
        lo, hi = POWER[zone]
        return {"power": (round(a.ftp * lo), round(a.ftp * hi))}
    if a.lthr and zone in HR:
        lo, hi = HR[zone]
        return {"hr": (round(a.lthr * lo), round(a.lthr * hi))}
    return {}


def _clamp(value: int, low: int, high: int) -> int:
    return max(low, min(high, value))


def _half(km: float) -> float:
    return round(km * 2) / 2


def _warm(a: Athlete) -> Block:
    return Block("warmup", distance_m=WARM_KM * 1000, pace=a.paces["easy"])


def _cool(a: Athlete) -> Block:
    return Block("cooldown", distance_m=COOL_KM * 1000, pace=a.paces["easy"])


def _work(km: float) -> float:
    return max(km - WARM_KM - COOL_KM, 1.6)


# ─── Generadores de carrera (presupuesto en km) ──────────────────────────────


def _steady(a: Athlete, v: dict, km: float, phase: str | None) -> Built:
    """Rodaje continuo; con `strides`, termina con rectas de 20 s a ritmo R."""
    n = v.get("strides", 0)
    stride_km = round(n * 0.12, 1)
    blocks = [Block("steady", distance_m=round((km - stride_km) * 1000), pace=_pace(a, v.get("pace", "easy")))]
    if n:
        blocks.append(Block("interval", duration_s=20, repeat=n, pace=a.paces["repetition"], recovery_duration_s=60,
                            label="rectas"))  # fmt: skip
    return Built(blocks, km=round(km, 1))


def _parts(a: Athlete, v: dict, km: float, phase: str | None) -> Built:
    """Progresivo: tramos seguidos, cada uno a un ritmo y con su parte del total."""
    parts = v["parts"]
    sizes = [max(_half(km * share), 0.5) for _, share in parts[1:]]
    first = km - sum(sizes)
    blocks = [Block("steady", distance_m=round(d * 1000), pace=_pace(a, name))
              for (name, _), d in zip(parts, [first, *sizes], strict=True)]  # fmt: skip
    return Built(blocks, km=round(km, 1))


def _long_blocks(a: Athlete, v: dict, km: float, phase: str | None) -> Built:
    """Tirada larga con bloques a ritmo de maratón separados por 1 km suave (al menos 3 km de rodaje antes)."""
    n, size = v["n"], v["block_km"]
    while n > 1 and 3 + n * size + (n - 1) + COOL_KM > km:
        n -= 1
    if 3 + n * size + COOL_KM > km:
        return _steady(a, {}, km, phase)
    warm = km - n * size - (n - 1) - COOL_KM
    blocks = [Block("steady", distance_m=round(warm * 1000), pace=a.paces["easy"]),
              Block("interval", distance_m=size * 1000, repeat=n, pace=a.paces["marathon"],
                    recovery_distance_m=1000 if n > 1 else None), _cool(a)]  # fmt: skip
    return Built(blocks, km=round(km, 1))


def _long_finish(a: Athlete, v: dict, km: float, phase: str | None) -> Built:
    fin = max(_half(km * v["share"]), 1.0)
    blocks = [Block("steady", distance_m=round((km - fin) * 1000), pace=a.paces["easy"]),
              Block("steady", distance_m=fin * 1000, pace=_pace(a, v["pace"]))]  # fmt: skip
    return Built(blocks, km=round(km, 1))


def _reps_dist(a: Athlete, v: dict, km: float, phase: str | None) -> Built:
    """Repeticiones por distancia, tantas como quepan en el presupuesto (entre `min` y `max`)."""
    rep = v["rep_m"] / 1000
    work = _work(km)
    if v.get("race_share") and a.race_distance_m:
        work = min(work, a.race_distance_m / 1000 * v["race_share"])
    reps = _clamp(math.floor(work / rep + 1e-9), v["min"], v["max"])
    pace = _pace(a, v["pace"])
    rec = v.get("rec_s") or round(rep * _mid(pace) * v.get("rec_ratio", 0.5))
    blocks = [_warm(a), Block("interval", distance_m=v["rep_m"], repeat=reps, pace=pace, recovery_duration_s=rec,
                              label=v.get("label", "")), _cool(a)]  # fmt: skip
    return Built(blocks, km=round(WARM_KM + COOL_KM + reps * rep, 1))


def _reps_time(a: Athlete, v: dict, km: float, phase: str | None) -> Built:
    """Repeticiones por tiempo (sin ritmo = por sensaciones, como en las cuestas), opcionalmente en tandas."""
    pace = _pace(a, v.get("pace"))
    est = pace or a.paces["threshold"]
    rep_km = v["rep_s"] / _mid(est)
    sets = v.get("sets", 1)
    reps = _clamp(math.floor(_work(km) / (rep_km * sets) + 1e-9), v["min"], v["max"])
    hr = None
    if v.get("hr") and a.lthr:
        lo, hi = HR[v["hr"]]
        hr = (round(a.lthr * lo), round(a.lthr * hi))
    blocks = [_warm(a)]
    for s in range(sets):
        if s:
            blocks.append(Block("recovery", duration_s=v.get("set_rec_s", 180)))
        blocks.append(Block("interval", duration_s=v["rep_s"], repeat=reps, pace=pace, hr=hr,
                            recovery_duration_s=v["rec_s"], label=v.get("label", "")))  # fmt: skip
    blocks.append(_cool(a))
    return Built(blocks, km=round(WARM_KM + COOL_KM + reps * sets * rep_km, 1))


def _ladder(a: Athlete, v: dict, km: float, phase: str | None) -> Built:
    """Pirámide o escalera: repeticiones de distinta longitud; si no caben, se recortan por los extremos."""
    pace = _pace(a, v["pace"])
    by_time = "reps_s" in v
    items = list(v["reps_s"] if by_time else v["reps_m"])

    def rep_km(x: float) -> float:
        return x / _mid(pace) if by_time else x / 1000

    work = _work(km)
    while sum(map(rep_km, items)) > work and len(items) > 2:
        items = items[1:-1] if v.get("symmetric") else items[:-1]
    blocks = [_warm(a)]
    for i, x in enumerate(items):
        if i:
            prev = items[i - 1]
            blocks.append(Block("recovery", duration_s=round((prev if by_time else prev / 1000 * _mid(pace))
                                                             * v.get("rec_ratio", 0.5))))  # fmt: skip
        blocks.append(Block("interval", duration_s=x if by_time else None, distance_m=None if by_time else x,
                            pace=pace))  # fmt: skip
    blocks.append(_cool(a))
    return Built(blocks, km=round(WARM_KM + COOL_KM + sum(map(rep_km, items)), 1))


def _continuous(a: Athlete, v: dict, km: float, phase: str | None) -> Built:
    """Bloque continuo de calidad (tempo, ritmo de carrera) entre calentamiento y vuelta a la calma."""
    work = _work(km)
    if v.get("race_share") and a.race_distance_m:
        share = v["race_share"] * (2 / 3 if phase == "taper" else 1)
        work = min(work, a.race_distance_m / 1000 * share)
    steady = _half(max(1.0, min(work, v.get("max_km", 99))))
    blocks = [_warm(a), Block("steady", distance_m=steady * 1000, pace=_pace(a, v["pace"])), _cool(a)]
    return Built(blocks, km=round(WARM_KM + COOL_KM + steady, 1))


def _cutdown(a: Athlete, v: dict, km: float, phase: str | None) -> Built:
    """Tramos seguidos cada vez más rápidos (de maratón a umbral y a VO2max)."""
    paces = v["paces"]
    each = v["each_km"]
    while each > 0.5 and len(paces) * each > _work(km):
        each -= 0.5
    blocks = [_warm(a), *(Block("steady", distance_m=each * 1000, pace=_pace(a, p)) for p in paces), _cool(a)]
    return Built(blocks, km=round(WARM_KM + COOL_KM + len(paces) * each, 1))


def _over_under(a: Athlete, v: dict, km: float, phase: str | None) -> Built:
    """Cambios encima y debajo del umbral sin parar, en tandas de `reps` con 3 min de trote entre tandas."""
    over, under = _pace(a, "over"), a.paces["marathon"]
    set_km = v["reps"] * (v["over_s"] / _mid(over) + v["under_s"] / _mid(under))
    sets = _clamp(math.floor(_work(km) / set_km + 1e-9), 1, 3)
    blocks = [_warm(a)]
    for s in range(sets):
        if s:
            blocks.append(Block("recovery", duration_s=180))
        for _ in range(v["reps"]):
            blocks.append(Block("interval", duration_s=v["over_s"], pace=over, label="encima"))
            blocks.append(Block("steady", duration_s=v["under_s"], pace=under, label="debajo"))
    blocks.append(_cool(a))
    return Built(blocks, km=round(WARM_KM + COOL_KM + sets * set_km, 1))


def _drills(a: Athlete, v: dict, km: float, phase: str | None) -> Built:
    n = v.get("strides", 6)
    easy = max(km - COOL_KM - n * 0.12 - v["drills_min"] * 0.1, 1.5)
    blocks = [Block("warmup", distance_m=round(easy * 1000), pace=a.paces["easy"]),
              Block("steady", duration_s=v["drills_min"] * 60, label=v.get("label", "técnica")),
              Block("interval", duration_s=20, repeat=n, pace=a.paces["repetition"], recovery_duration_s=60,
                    label="rectas"), _cool(a)]  # fmt: skip
    return Built(blocks, km=round(km, 1))


# ─── Generadores de bici (presupuesto en minutos) ────────────────────────────


def _bike_steady(a: Athlete, v: dict, minutes: float, phase: str | None) -> Built:
    minutes = min(minutes, v.get("max_min", 600))
    return Built([Block("steady", duration_s=minutes * 60, **_zone(a, v["zone"]))], minutes=round(minutes))


def _bike_reps(a: Athlete, v: dict, minutes: float, phase: str | None) -> Built:
    """Repeticiones en tandas, con calentamiento de 15 min y vuelta a la calma de 10 min."""
    sets, set_rec = v.get("sets", 1), v.get("set_rec_s", 300)
    work_s = (minutes * 60 - BIKE_WARM_S - BIKE_COOL_S - (sets - 1) * set_rec) / sets
    reps = _clamp(math.floor((work_s + v["rec_s"]) / (v["rep_s"] + v["rec_s"]) + 1e-9), v["min"], v["max"])
    extra = {"cadence": v["cadence"]} if v.get("cadence") else {}
    blocks = [Block("warmup", duration_s=BIKE_WARM_S, **_zone(a, "z2"))]
    for s in range(sets):
        if s:
            blocks.append(Block("recovery", duration_s=set_rec, **_zone(a, "z1")))
        blocks.append(Block("interval", duration_s=v["rep_s"], repeat=reps, recovery_duration_s=v["rec_s"],
                            label=v.get("label", ""), **_zone(a, v["zone"]), **extra))  # fmt: skip
    blocks.append(Block("cooldown", duration_s=BIKE_COOL_S, **_zone(a, "z1")))
    total = BIKE_WARM_S + BIKE_COOL_S + sets * (reps * v["rep_s"] + (reps - 1) * v["rec_s"]) + (sets - 1) * set_rec
    return Built(blocks, minutes=round(total / 60))


def _bike_over_under(a: Athlete, v: dict, minutes: float, phase: str | None) -> Built:
    set_s = v["reps"] * (v["over_s"] + v["under_s"])
    sets = _clamp(math.floor((minutes * 60 - BIKE_WARM_S - BIKE_COOL_S + 300) / (set_s + 300) + 1e-9), 1, 4)
    blocks = [Block("warmup", duration_s=BIKE_WARM_S, **_zone(a, "z2"))]
    for s in range(sets):
        if s:
            blocks.append(Block("recovery", duration_s=300, **_zone(a, "z1")))
        for _ in range(v["reps"]):
            blocks.append(Block("interval", duration_s=v["over_s"], label="encima", **_zone(a, "over")))
            blocks.append(Block("steady", duration_s=v["under_s"], label="debajo", **_zone(a, "ss")))
    blocks.append(Block("cooldown", duration_s=BIKE_COOL_S, **_zone(a, "z1")))
    return Built(blocks, minutes=round((BIKE_WARM_S + BIKE_COOL_S + sets * set_s + (sets - 1) * 300) / 60))


# ─── Fuerza (presupuesto en minutos) ─────────────────────────────────────────


def _strength(a: Athlete, v: dict, minutes: float, phase: str | None) -> Built:
    exercises = [{"ejercicio": name, "series": sets, "reps": reps, "rpe": rpe} for name, sets, reps, rpe in v["ex"]]
    return Built([], minutes=v["min"], exercises=exercises)


def exercise_line(e: dict) -> str:
    rpe = f" · RPE {e['rpe']}" if e.get("rpe") else ""
    return f"• {e['ejercicio']}: {e['series']}×{e['reps']}{rpe}"


# ─── Catálogo ────────────────────────────────────────────────────────────────

QUALITY = ("base", "build", "peak")
HARD = ("build", "peak")
RUN, BIKE, GYM = "running", "cycling", "strength"

TEMPLATES: tuple[Template, ...] = (
    # Carrera · rodajes
    Template(
        "rodaje_aerobico",
        RUN,
        "easy",
        "aerobico",
        "Rodaje aeróbico",
        "Construye la base aeróbica: capilares, mitocondrias y economía con poco desgaste.",
        "Ritmo conversacional. Si el pulso sube a Z3, baja el ritmo.",
        _steady,
        ({"pace": "easy"},),
        stress=1,
        tags=("rodaje",),
    ),
    Template(
        "rodaje_regenerativo",
        RUN,
        "easy",
        "recuperacion",
        "Rodaje regenerativo",
        "Mueve las piernas para recuperar sin añadir fatiga.",
        "Muy suave, más lento de lo que te pide el cuerpo. Mejor corto que largo.",
        _steady,
        ({"pace": "recovery"},),
        stress=1,
        tags=("rodaje",),
    ),
    Template(
        "rodaje_rectas",
        RUN,
        "easy",
        "neuromuscular",
        "Rodaje con rectas",
        "Rodaje suave con rectas para ganar soltura y economía sin cansarte.",
        "Al final, rectas de 20 s rápidas pero relajadas (no a tope), con 1 min andando o trotando.",
        _steady,
        ({"pace": "easy", "strides": 6, "name": "6 rectas"}, {"pace": "easy", "strides": 8, "name": "8 rectas"}),
        stress=1,
        avoid=("isquio",),
        tags=("rodaje", "rectas"),
    ),
    Template(
        "rodaje_progresivo",
        RUN,
        "progressive",
        "aerobico",
        "Rodaje progresivo",
        "Empieza suave y termina a ritmo de maratón o umbral: aeróbico con un toque de calidad.",
        "Cada tramo un poco más rápido que el anterior, sin cambios bruscos.",
        _parts,
        ({"parts": (("easy", 0.6), ("marathon", 0.3), ("threshold", 0.1))},),
        phases=QUALITY,
        stress=2,
        tags=("progresivo",),
    ),
    Template(
        "tecnica_carrera",
        RUN,
        "technique",
        "tecnica",
        "Técnica de carrera y rectas",
        "Mejora la mecánica de carrera (apoyo, cadencia, braceo).",
        "Tras el rodaje: skipping, talones al glúteo, multisaltos suaves y rectas progresivas.",
        _drills,
        ({"drills_min": 10, "strides": 6},),
        stress=1,
        tags=("tecnica",),
    ),
    # Carrera · tiradas largas
    Template(
        "larga_continua",
        RUN,
        "long",
        "aerobico",
        "Tirada larga",
        "Resistencia aeróbica y adaptación muscular al tiempo de pie.",
        "Suave y constante. Bebe e ingiere hidratos si pasa de 75 min.",
        _steady,
        ({"pace": "easy"},),
        stress=3,
        tags=("larga",),
    ),
    Template(
        "larga_progresiva",
        RUN,
        "long",
        "aerobico",
        "Tirada larga progresiva",
        "Resistencia aeróbica terminando con las piernas cansadas a un ritmo más vivo.",
        "Sube el ritmo por tramos; el último, cómodo pero exigente.",
        _parts,
        (
            {"parts": (("easy", 0.7), ("marathon", 0.3)), "name": "final a ritmo de maratón"},
            {"parts": (("easy", 0.55), ("marathon", 0.3), ("threshold", 0.15)), "name": "en tres tramos"},
        ),
        phases=QUALITY,
        stress=3,
        tags=("larga", "progresivo"),
    ),
    Template(
        "larga_bloques_maraton",
        RUN,
        "long",
        "especifico",
        "Tirada larga con bloques a ritmo de maratón",
        "Ensaya el ritmo de carrera con fatiga acumulada (específico de media y maratón).",
        "Bloques a ritmo de maratón separados por 1 km suave. Prueba geles y bebida de carrera.",
        _long_blocks,
        ({"block_km": 3, "n": 3, "name": "3 × 3 km"}, {"block_km": 5, "n": 2, "name": "2 × 5 km"}),
        phases=HARD,
        min_level=2,
        stress=4,
        tags=("larga",),
        min_race_m=21_000,
    ),
    Template(
        "larga_final_rapido",
        RUN,
        "long",
        "especifico",
        "Tirada larga con final rápido",
        "Aprender a apretar con las piernas cansadas, como en el final de una carrera.",
        "Todo suave menos el tramo final, que va a ritmo vivo y controlado.",
        _long_finish,
        (
            {"share": 0.25, "pace": "marathon", "name": "final a ritmo de maratón"},
            {"share": 0.12, "pace": "threshold", "name": "final a umbral"},
        ),
        phases=HARD,
        min_level=2,
        stress=4,
        tags=("larga",),
    ),
    # Carrera · umbral
    Template(
        "umbral_crucero",
        RUN,
        "threshold",
        "umbral",
        "Intervalos de crucero",
        "Sube el umbral de lactato: el ritmo que aguantas una hora.",
        "Ritmo «cómodamente duro»: podrías decir frases cortas. Recuperación trotando.",
        _reps_dist,
        (
            {"rep_m": 1000, "pace": "threshold", "rec_s": 60, "min": 2, "max": 8, "name": "1000 m"},
            {"rep_m": 1600, "pace": "threshold", "rec_s": 60, "min": 2, "max": 6, "name": "1600 m"},
            {"rep_m": 2000, "pace": "threshold", "rec_s": 90, "min": 2, "max": 5, "name": "2000 m"},
        ),
        stress=3,
        tags=("umbral", "series"),
    ),
    Template(
        "umbral_continuo",
        RUN,
        "threshold",
        "umbral",
        "Umbral continuo (tempo)",
        "Umbral de lactato y fortaleza mental para sostener un ritmo exigente.",
        "Un solo bloque a ritmo umbral, sin parar. Empieza contenido.",
        _continuous,
        ({"pace": "threshold", "max_km": 5, "name": "corto"}, {"pace": "threshold", "max_km": 8, "name": "largo"}),
        phases=HARD,
        stress=4,
        tags=("umbral", "tempo"),
    ),
    Template(
        "umbral_over_under",
        RUN,
        "threshold",
        "umbral",
        "Cambios encima y debajo del umbral",
        "Enseña al cuerpo a reciclar lactato a ritmo de carrera.",
        "Alterna sin parar un poco más rápido que el umbral y a ritmo de maratón.",
        _over_under,
        (
            {"reps": 4, "over_s": 60, "under_s": 60, "name": "1'/1'"},
            {"reps": 3, "over_s": 120, "under_s": 60, "name": "2'/1'"},
        ),
        phases=HARD,
        min_level=2,
        stress=4,
        tags=("umbral", "series"),
    ),
    Template(
        "umbral_noruego",
        RUN,
        "threshold",
        "umbral",
        "Umbral noruego (subumbral)",
        "Mucho volumen cerca del umbral con poca fatiga (método noruego).",
        "Siempre un poco por debajo del umbral: debe parecerte fácil para lo que es.",
        _reps_dist,
        (
            {"rep_m": 1000, "pace": "threshold_low", "rec_s": 60, "min": 5, "max": 10, "name": "1000 m"},
            {"rep_m": 2000, "pace": "threshold_low", "rec_s": 60, "min": 3, "max": 5, "name": "2000 m"},
        ),
        phases=("base", "build"),
        min_level=3,
        stress=3,
        tags=("umbral", "series"),
    ),
    Template(
        "umbral_cut_down",
        RUN,
        "threshold",
        "umbral",
        "Cut-down",
        "Tramos cada vez más rápidos: del ritmo de maratón al de VO2max.",
        "Sin pausa entre tramos. El último, rápido pero con técnica.",
        _cutdown,
        (
            {"paces": ("marathon", "threshold", "interval"), "each_km": 2, "name": "3 tramos"},
            {"paces": ("marathon", "threshold", "threshold", "interval"), "each_km": 1.5, "name": "4 tramos"},
        ),
        phases=HARD,
        min_level=2,
        stress=4,
        tags=("umbral", "progresivo"),
    ),
    # Carrera · VO2max, cuestas y velocidad
    Template(
        "vo2_series",
        RUN,
        "intervals",
        "vo2max",
        "Series de VO2max",
        "Sube el VO2max: el techo de tu motor aeróbico.",
        "Duras pero todas iguales. Recupera trotando suave.",
        _reps_dist,
        (
            {"rep_m": 1000, "pace": "interval", "rec_ratio": 0.6, "min": 3, "max": 8, "name": "1000 m"},
            {"rep_m": 800, "pace": "interval", "rec_ratio": 0.6, "min": 3, "max": 8, "name": "800 m"},
            {"rep_m": 1200, "pace": "interval", "rec_ratio": 0.6, "min": 3, "max": 6, "name": "1200 m"},
        ),
        phases=HARD,
        stress=4,
        tags=("series",),
    ),
    Template(
        "vo2_billat",
        RUN,
        "intervals",
        "vo2max",
        "30/30 de Billat",
        "Mucho tiempo cerca del VO2max con un esfuerzo llevadero.",
        "30 s rápidos (ritmo de 3 km) y 30 s trotando, sin parar. Para si no mantienes el ritmo.",
        _reps_time,
        (
            {"rep_s": 30, "rec_s": 30, "pace": "interval", "min": 8, "max": 20, "name": "30/30"},
            {"rep_s": 60, "rec_s": 60, "pace": "interval", "min": 5, "max": 12, "name": "60/60"},
            {
                "rep_s": 30,
                "rec_s": 30,
                "pace": "interval",
                "min": 6,
                "max": 10,
                "sets": 2,
                "set_rec_s": 180,
                "name": "2 tandas de 30/30",
            },
        ),
        phases=QUALITY,
        stress=4,
        tags=("series",),
    ),
    Template(
        "vo2_minutos",
        RUN,
        "intervals",
        "vo2max",
        "Series largas de VO2max",
        "Estímulo clásico de VO2max: repeticiones de 2 a 4 min.",
        "Ritmo de 3–5 km, controlado; la última igual que la primera.",
        _reps_time,
        (
            {"rep_s": 180, "rec_s": 120, "pace": "interval", "min": 4, "max": 6, "name": "3 min"},
            {"rep_s": 120, "rec_s": 90, "pace": "interval", "min": 5, "max": 8, "name": "2 min"},
            {"rep_s": 240, "rec_s": 180, "pace": "interval", "min": 3, "max": 5, "name": "4 min"},
        ),
        phases=HARD,
        min_level=1,
        stress=5,
        tags=("series",),
    ),
    Template(
        "cuestas_cortas",
        RUN,
        "intervals",
        "neuromuscular",
        "Cuestas cortas",
        "Fuerza específica y potencia: reclutas más fibras con poco impacto.",
        "Cuesta del 6–10 %. Subida explosiva con buena técnica, bajada andando.",
        _reps_time,
        (
            {"rep_s": 15, "rec_s": 90, "min": 6, "max": 10, "label": "cuesta", "name": "15 s"},
            {"rep_s": 30, "rec_s": 120, "min": 6, "max": 10, "label": "cuesta", "name": "30 s"},
        ),
        phases=("base", "build"),
        stress=3,
        avoid=("aquiles", "gemelo", "fascia", "isquio"),
        tags=("cuestas", "series"),
    ),
    Template(
        "cuestas_largas",
        RUN,
        "intervals",
        "vo2max",
        "Cuestas largas",
        "VO2max y fuerza a la vez, con menos impacto que en llano.",
        "Cuesta suave (4–6 %). Esfuerzo de series de 5 km; bajada trotando.",
        _reps_time,
        (
            {"rep_s": 90, "rec_s": 120, "min": 5, "max": 8, "hr": "vo2", "label": "cuesta", "name": "90 s"},
            {"rep_s": 120, "rec_s": 150, "min": 4, "max": 7, "hr": "vo2", "label": "cuesta", "name": "2 min"},
        ),
        phases=("base", "build"),
        stress=4,
        avoid=("aquiles",),
        tags=("cuestas", "series"),
    ),
    Template(
        "cuestas_kenianas",
        RUN,
        "intervals",
        "vo2max",
        "Cuestas kenianas",
        "Circuito continuo: subida fuerte y bajada a ritmo vivo. Fuerza, VO2max y técnica.",
        "Sube con zancada corta y rápida; baja relajado pero sin parar.",
        _reps_time,
        (
            {"rep_s": 45, "rec_s": 45, "min": 10, "max": 20, "label": "cuesta", "name": "45/45"},
            {"rep_s": 75, "rec_s": 60, "min": 8, "max": 14, "label": "cuesta", "name": "75/60"},
        ),
        phases=("base", "build"),
        min_level=2,
        stress=4,
        avoid=("aquiles", "rodilla"),
        tags=("cuestas",),
    ),
    Template(
        "fartlek",
        RUN,
        "intervals",
        "vo2max",
        "Fartlek",
        "Cambios de ritmo por sensaciones: VO2max y umbral sin agobio.",
        "Cambios fuertes y recuperación trotando, sin parar.",
        _reps_time,
        (
            {"rep_s": 60, "rec_s": 60, "pace": "interval", "min": 6, "max": 12, "name": "1'/1'"},
            {"rep_s": 120, "rec_s": 60, "pace": "threshold", "min": 5, "max": 10, "name": "2'/1'"},
        ),
        phases=QUALITY,
        stress=3,
        tags=("fartlek",),
    ),
    Template(
        "fartlek_mona",
        RUN,
        "intervals",
        "vo2max",
        "Fartlek Mona",
        "El fartlek de Steve Moneghetti: cambios cada vez más cortos.",
        "Recuperación igual de larga que el cambio, trotando.",
        _ladder,
        ({"reps_s": (90, 90, 60, 60, 60, 60, 30, 30, 30, 30, 15, 15, 15, 15), "pace": "interval", "rec_ratio": 1.0},),
        phases=QUALITY,
        stress=4,
        tags=("fartlek", "series"),
    ),
    Template(
        "piramide",
        RUN,
        "intervals",
        "vo2max",
        "Pirámide",
        "Combina ritmos de VO2max en distintas distancias para no aburrirte.",
        "Ritmo de series en todas; recuperación la mitad del tiempo de la anterior.",
        _ladder,
        (
            {"reps_m": (400, 800, 1200, 800, 400), "pace": "interval", "symmetric": True, "name": "400–1200"},
            {"reps_m": (200, 400, 600, 800, 600, 400, 200), "pace": "interval", "symmetric": True, "name": "200–800"},
        ),
        phases=HARD,
        min_level=2,
        stress=4,
        tags=("series", "pista"),
    ),
    Template(
        "escalera",
        RUN,
        "intervals",
        "vo2max",
        "Escalera",
        "Repeticiones cada vez más largas a ritmo de VO2max.",
        "Ritmo constante en todas; la recuperación crece con la repetición.",
        _ladder,
        (
            {"reps_m": (400, 600, 800, 1000, 1200), "pace": "interval", "name": "400–1200 m"},
            {"reps_s": (60, 120, 180, 240), "pace": "interval", "name": "1–4 min"},
        ),
        phases=HARD,
        min_level=2,
        stress=4,
        tags=("series",),
    ),
    Template(
        "pista_velocidad",
        RUN,
        "intervals",
        "anaerobico",
        "Series cortas en pista",
        "Velocidad y economía de carrera a ritmo de 1500 m.",
        "Rápidas y relajadas, con recuperación completa.",
        _reps_dist,
        (
            {"rep_m": 400, "pace": "repetition", "rec_s": 120, "min": 6, "max": 12, "name": "400 m"},
            {"rep_m": 200, "pace": "repetition", "rec_s": 75, "min": 8, "max": 16, "name": "200 m"},
        ),
        phases=HARD,
        min_level=2,
        stress=4,
        avoid=("aquiles", "fascia", "tibia", "isquio"),
        tags=("pista", "series"),
    ),
    # Carrera · específico
    Template(
        "ritmo_carrera",
        RUN,
        "race_pace",
        "especifico",
        "Ritmo de carrera",
        "Automatiza el ritmo objetivo de la carrera.",
        "Ensaya el ritmo objetivo con el material que llevarás ese día.",
        _continuous,
        ({"pace": "race", "race_share": 0.75},),
        phases=("build", "peak", "taper"),
        stress=3,
        tags=("ritmo",),
    ),
    Template(
        "ritmo_carrera_bloques",
        RUN,
        "race_pace",
        "especifico",
        "Bloques a ritmo de carrera",
        "Más tiempo a ritmo de carrera troceándolo en bloques.",
        "Bloques al ritmo objetivo con 90 s trotando. Sin pasarte de ritmo.",
        _reps_dist,
        (
            {"rep_m": 2000, "pace": "race", "rec_s": 90, "min": 2, "max": 5, "race_share": 0.8, "name": "2 km"},
            {"rep_m": 3000, "pace": "race", "rec_s": 120, "min": 2, "max": 4, "race_share": 0.8, "name": "3 km"},
            {"rep_m": 1000, "pace": "race", "rec_s": 60, "min": 3, "max": 8, "race_share": 0.8, "name": "1 km"},
        ),
        phases=("build", "peak", "taper"),
        stress=3,
        tags=("ritmo", "series"),
    ),
    Template(
        "simulacion_carrera",
        RUN,
        "race_pace",
        "especifico",
        "Simulación de carrera",
        "Ensayo general: ritmo, material, desayuno y estrategia del día de la carrera.",
        "A la hora de la carrera y con lo que vas a desayunar. Ritmo objetivo exacto.",
        _continuous,
        ({"pace": "race", "race_share": 0.6},),
        phases=("peak",),
        min_level=2,
        stress=4,
        tags=("ritmo",),
    ),
    # Carrera · trail
    Template(
        "trail_subida",
        RUN,
        "trail",
        "umbral",
        "Subida larga con bastones",
        "Fuerza y umbral en subida, específico de montaña.",
        "Subida continua al ritmo que aguantarías 1 h; alterna correr y andar rápido con bastones.",
        _reps_time,
        ({"rep_s": 480, "rec_s": 300, "min": 2, "max": 5, "hr": "tempo", "label": "subida", "name": "8 min"},),
        phases=QUALITY,
        min_level=2,
        stress=4,
        tags=("trail", "cuestas"),
    ),
    Template(
        "trail_bajada",
        RUN,
        "trail",
        "tecnica",
        "Bajada técnica",
        "Técnica y fuerza excéntrica para bajar rápido y sin miedo.",
        "Bajadas con pasos cortos y mirada adelantada; subida andando para recuperar.",
        _reps_time,
        ({"rep_s": 120, "rec_s": 240, "min": 4, "max": 8, "label": "bajada", "name": "2 min"},),
        phases=("base", "build"),
        min_level=2,
        stress=3,
        avoid=("rodilla", "tibia"),
        tags=("trail",),
    ),
    # Bici
    Template(
        "bici_regenerativa",
        BIKE,
        "easy",
        "recuperacion",
        "Bici regenerativa",
        "Recuperar moviendo las piernas sin carga.",
        "Desarrollo suave y cadencia alta, sin apretar.",
        _bike_steady,
        ({"zone": "z1", "max_min": 60},),
        stress=1,
        tags=("bici", "rodillo"),
    ),
    Template(
        "bici_z2",
        BIKE,
        "long",
        "aerobico",
        "Fondo en Z2",
        "Base aeróbica y eficiencia en grasas.",
        "Constante en Z2; come cada 45 min si pasa de 90 min.",
        _bike_steady,
        ({"zone": "z2"},),
        stress=2,
        tags=("bici", "fondo"),
    ),
    Template(
        "bici_tempo",
        BIKE,
        "tempo",
        "aerobico",
        "Tempo",
        "Resistencia muscular a intensidad media.",
        "Bloques en Z3, cadencia 85–95.",
        _bike_reps,
        ({"rep_s": 1200, "rec_s": 300, "zone": "tempo", "min": 1, "max": 3, "name": "bloques de 20 min"},),
        phases=QUALITY,
        stress=3,
        tags=("bici",),
    ),
    Template(
        "bici_sweet_spot",
        BIKE,
        "threshold",
        "umbral",
        "Sweet spot",
        "El máximo beneficio de umbral por unidad de fatiga.",
        "88–93 % del FTP, sin picos.",
        _bike_reps,
        (
            {"rep_s": 720, "rec_s": 240, "zone": "ss", "min": 2, "max": 4, "name": "12 min"},
            {"rep_s": 900, "rec_s": 300, "zone": "ss", "min": 2, "max": 3, "name": "15 min"},
            {"rep_s": 1200, "rec_s": 300, "zone": "ss", "min": 2, "max": 3, "name": "20 min"},
        ),
        phases=QUALITY,
        stress=3,
        tags=("bici", "umbral"),
    ),
    Template(
        "bici_umbral",
        BIKE,
        "threshold",
        "umbral",
        "Umbral",
        "Sube el FTP.",
        "Al 95–100 % del FTP, constante.",
        _bike_reps,
        (
            {"rep_s": 1200, "rec_s": 300, "zone": "threshold", "min": 2, "max": 2, "name": "2×20"},
            {"rep_s": 600, "rec_s": 180, "zone": "threshold", "min": 3, "max": 4, "name": "10 min"},
        ),
        phases=HARD,
        stress=4,
        tags=("bici", "umbral"),
    ),
    Template(
        "bici_over_under",
        BIKE,
        "threshold",
        "umbral",
        "Over-unders",
        "Tolerancia y reciclado de lactato por encima y por debajo del FTP.",
        "Alterna sin parar 1 min encima del FTP y 2 min en sweet spot.",
        _bike_over_under,
        ({"reps": 3, "over_s": 60, "under_s": 120},),
        phases=HARD,
        min_level=2,
        stress=4,
        tags=("bici", "umbral"),
    ),
    Template(
        "bici_vo2",
        BIKE,
        "intervals",
        "vo2max",
        "VO2max en bici",
        "Sube el VO2max.",
        "106–120 % del FTP; recupera el mismo tiempo pedaleando suave.",
        _bike_reps,
        (
            {"rep_s": 300, "rec_s": 300, "zone": "vo2", "min": 4, "max": 5, "name": "5 min"},
            {"rep_s": 240, "rec_s": 240, "zone": "vo2", "min": 4, "max": 6, "name": "4 min"},
            {"rep_s": 180, "rec_s": 180, "zone": "vo2", "min": 5, "max": 6, "name": "3 min"},
        ),
        phases=HARD,
        stress=5,
        tags=("bici", "series"),
    ),
    Template(
        "bici_30_15",
        BIKE,
        "intervals",
        "vo2max",
        "30/15 (Rønnestad)",
        "Más tiempo cerca del VO2max que con series largas.",
        "30 s fuerte y 15 s suave, en tandas.",
        _bike_reps,
        (
            {
                "rep_s": 30,
                "rec_s": 15,
                "zone": "vo2",
                "min": 10,
                "max": 13,
                "sets": 3,
                "set_rec_s": 180,
                "name": "3 tandas",
            },
        ),
        phases=HARD,
        min_level=2,
        stress=5,
        tags=("bici", "series"),
    ),
    Template(
        "bici_sprints",
        BIKE,
        "neuromuscular",
        "neuromuscular",
        "Sprints",
        "Potencia máxima y reclutamiento neuromuscular.",
        "A tope, de pie, con recuperación completa.",
        _bike_reps,
        (
            {"rep_s": 12, "rec_s": 300, "zone": "sprint", "min": 6, "max": 10, "name": "12 s"},
            {"rep_s": 20, "rec_s": 300, "zone": "sprint", "min": 5, "max": 8, "name": "20 s"},
        ),
        phases=QUALITY,
        min_level=2,
        stress=3,
        tags=("bici", "series"),
    ),
    Template(
        "bici_cadencia",
        BIKE,
        "technique",
        "tecnica",
        "Cadencia alta",
        "Pedaleo redondo y eficiente.",
        "Bloques a 100–110 rpm con poca carga; sin rebotar en el sillín.",
        _bike_reps,
        ({"rep_s": 120, "rec_s": 120, "zone": "z2", "cadence": (100, 110), "min": 5, "max": 8},),
        stress=1,
        tags=("bici", "rodillo"),
    ),
    Template(
        "bici_fuerza",
        BIKE,
        "tempo",
        "fuerza",
        "Fuerza-resistencia a baja cadencia",
        "Fuerza específica sobre la bici.",
        "Desarrollo duro a 55–65 rpm, sentado y con el tronco quieto.",
        _bike_reps,
        ({"rep_s": 480, "rec_s": 240, "zone": "tempo", "cadence": (55, 65), "min": 3, "max": 5},),
        phases=("base", "build"),
        stress=3,
        avoid=("rodilla",),
        tags=("bici",),
    ),
    # Fuerza
    Template(
        "fuerza_maxima",
        GYM,
        "strength",
        "fuerza",
        "Fuerza máxima",
        "Más fuerza y rigidez del tendón: mejora la economía de carrera.",
        "Pocas repeticiones con carga alta, técnica impecable y 2–3 min de descanso.",
        _strength,
        (
            {
                "name": "A",
                "min": 45,
                "ex": (
                    ("Sentadilla", 4, 4, 8),
                    ("Peso muerto rumano", 3, 5, 8),
                    ("Step-up con carga", 3, "6/pierna", 8),
                    ("Elevación de talones con carga", 3, 8, 8),
                    ("Plancha", 3, "40 s", None),
                ),
            },
            {
                "name": "B",
                "min": 45,
                "ex": (
                    ("Sentadilla búlgara", 4, "5/pierna", 8),
                    ("Hip thrust", 4, 5, 8),
                    ("Peso muerto a una pierna", 3, "6/pierna", 7),
                    ("Elevación de talones a una pierna", 3, 8, 8),
                    ("Pallof press", 3, "10/lado", None),
                ),
            },
        ),
        phases=("base", "build"),
        min_level=2,
        stress=3,
        avoid=("espalda",),
        tags=("fuerza", "gimnasio"),
    ),
    Template(
        "fuerza_resistencia",
        GYM,
        "strength",
        "fuerza",
        "Fuerza-resistencia",
        "Aguante muscular y prevención de lesiones, sin material pesado.",
        "Circuito: 30 s de descanso entre ejercicios y 2 min entre vueltas.",
        _strength,
        (
            {
                "name": "circuito",
                "min": 35,
                "ex": (
                    ("Zancadas", 3, "12/pierna", 6),
                    ("Sentadilla goblet", 3, 15, 6),
                    ("Puente de glúteo", 3, 15, 6),
                    ("Flexiones", 3, 12, 7),
                    ("Remo con banda", 3, 15, 6),
                    ("Plancha lateral", 3, "30 s/lado", None),
                ),
            },
        ),
        phases=QUALITY,
        stress=2,
        tags=("fuerza",),
    ),
    Template(
        "pliometria",
        GYM,
        "strength",
        "neuromuscular",
        "Pliometría",
        "Reactividad y rigidez del tobillo: más zancada con el mismo esfuerzo.",
        "Contactos cortos y explosivos. Para si pierdes calidad.",
        _strength,
        (
            {
                "name": "básica",
                "min": 25,
                "ex": (
                    ("Comba", 3, "30 s", 6),
                    ("Pogo jumps", 3, 15, 7),
                    ("Saltos al cajón", 3, 6, 7),
                    ("Saltos en zancada", 3, "6/pierna", 7),
                    ("Skipping", 3, "20 m", 6),
                ),
            },
        ),
        phases=("base", "build"),
        min_level=2,
        stress=3,
        avoid=("aquiles", "rodilla", "fascia", "tibia"),
        tags=("fuerza",),
    ),
    Template(
        "core_corredor",
        GYM,
        "core",
        "fuerza",
        "Core para corredores",
        "Estabilidad de tronco y pelvis para correr mejor cuando llega la fatiga.",
        "Lento y controlado, respirando.",
        _strength,
        (
            {
                "name": "básico",
                "min": 20,
                "ex": (
                    ("Plancha", 3, "40 s", None),
                    ("Plancha lateral", 3, "30 s/lado", None),
                    ("Bird dog", 3, "10/lado", None),
                    ("Dead bug", 3, 10, None),
                    ("Puente de glúteo a una pierna", 3, "10/pierna", None),
                ),
            },
        ),
        stress=1,
        tags=("fuerza", "core"),
    ),
    Template(
        "movilidad",
        GYM,
        "mobility",
        "movilidad",
        "Movilidad",
        "Rango de movimiento en cadera, tobillo y columna torácica.",
        "Sin rebotes; respira y relaja en cada posición.",
        _strength,
        (
            {
                "name": "general",
                "min": 20,
                "ex": (
                    ("Movilidad de tobillo contra la pared", 2, "10/lado", None),
                    ("90/90 de cadera", 2, "8/lado", None),
                    ("Estiramiento de flexores de cadera", 2, "40 s/lado", None),
                    ("Rotación torácica", 2, "10/lado", None),
                    ("Gato-camello", 2, 10, None),
                ),
            },
        ),
        stress=1,
        tags=("movilidad",),
    ),
    Template(
        "prevencion_rodilla",
        GYM,
        "prevention",
        "fuerza",
        "Prevención: rodilla",
        "Cuádriceps y glúteo fuertes para proteger la rodilla.",
        "Control lento; sin dolor por encima de 3/10.",
        _strength,
        (
            {
                "name": "rodilla",
                "min": 25,
                "ex": (
                    ("Sentadilla española (isométrica)", 4, "45 s", 6),
                    ("Step-down excéntrico", 3, "10/pierna", 6),
                    ("Puente a una pierna", 3, "12/pierna", 6),
                    ("Paso lateral con banda", 3, "15 pasos", 6),
                ),
            },
        ),
        stress=1,
        tags=("fuerza", "prevencion"),
    ),
    Template(
        "prevencion_aquiles",
        GYM,
        "prevention",
        "fuerza",
        "Prevención: Aquiles y gemelo",
        "Tendón de Aquiles y sóleo más resistentes (excéntricos de Alfredson).",
        "Bajada lenta en 3 s; sube con las dos piernas si molesta.",
        _strength,
        (
            {
                "name": "Aquiles",
                "min": 20,
                "ex": (
                    ("Excéntrico de talón, pierna recta", 3, 15, 6),
                    ("Excéntrico de talón, rodilla flexionada", 3, 15, 6),
                    ("Isometría de sóleo", 4, "45 s", 7),
                    ("Elevación de tibial anterior", 2, 15, None),
                ),
            },
        ),
        stress=1,
        tags=("fuerza", "prevencion"),
    ),
    Template(
        "prevencion_cadera",
        GYM,
        "prevention",
        "fuerza",
        "Prevención: cadera y glúteo",
        "Glúteo medio y aductores fuertes: menos cintilla, rodilla y cadera.",
        "Pelvis estable en todos los ejercicios.",
        _strength,
        (
            {
                "name": "cadera",
                "min": 25,
                "ex": (
                    ("Abducción tumbado de lado", 3, 15, None),
                    ("Almeja con banda", 3, 15, None),
                    ("Plancha Copenhague", 3, "20 s/lado", 7),
                    ("Peso muerto a una pierna", 3, "8/pierna", 6),
                    ("Puente a una pierna", 3, "12/pierna", 6),
                ),
            },
        ),
        stress=1,
        tags=("fuerza", "prevencion"),
    ),
)

BY_KEY = {t.key: t for t in TEMPLATES}


def _title(t: Template, vi: int) -> str:
    return f"{t.name} · {t.variants[vi]['name']}" if len(t.variants) > 1 else t.name


# Título → clave de la variante (para saber qué se hizo a partir de las sesiones guardadas).
KEY_BY_TITLE = {_title(t, i): f"{t.key}:{i}" for t in TEMPLATES for i in range(len(t.variants))}


def normalize_phase(phase: str | None) -> str | None:
    return PHASE_ALIASES.get(phase, phase) if phase else None


def instantiate(t: Template, vi: int, a: Athlete, budget: float, phase: str | None = None) -> Prescription:
    """Calcula la variante `vi` de la plantilla con los datos de la persona y el presupuesto."""
    built = t.builder(a, t.variants[vi], budget, normalize_phase(phase))
    return Prescription(f"{t.key}:{vi}", t, _title(t, vi), built.blocks, built.km, built.minutes, built.exercises)


def by_key(key: str, a: Athlete, budget: float, phase: str | None = None) -> Prescription:
    """Instancia una plantilla por su clave («plantilla» o «plantilla:variante»)."""
    name, _, vi = key.partition(":")
    t = BY_KEY.get(name)
    if t is None:
        raise KeyError(key)
    index = int(vi) if vi.isdigit() else 0
    if index >= len(t.variants):
        raise KeyError(key)
    return instantiate(t, index, a, budget, phase)


def eligible(t: Template, a: Athlete, phase: str | None = None, max_stress: int = 5, relax: bool = False) -> bool:
    """Si la plantilla encaja con la persona (lesiones siempre; fase, nivel y distancia salvo con `relax`)."""
    if a.injuries & set(t.avoid):
        return False
    if relax:
        return True
    phase = normalize_phase(phase)
    if phase and phase not in t.phases:
        return False
    if t.min_level > a.level or t.stress > max_stress:
        return False
    return not (t.min_race_m and (a.race_distance_m or 0) < t.min_race_m)


def score(t: Template, vi: int, a: Athlete, day: date, used: dict[str, date], missing: frozenset[str]) -> float:
    """
    Prioridad de una variante: castiga repetir (la misma variante dura en 14 días casi la descarta) y lo
    que no le gusta; premia lo que le gusta y el estímulo que falta.
    """
    s = 0.0
    tags = set(t.tags)
    if a.dislikes & tags:
        s -= 10
    if a.likes & tags:
        s += 2
    if missing & {t.kind, t.system, *tags}:
        s += 3
    last_v = used.get(f"{t.key}:{vi}")
    if last_v and 0 <= (day - last_v).days < STRICT_DAYS and t.stress >= 3:
        s -= 100
    elif last_v and 0 <= (day - last_v).days < RECENT_DAYS:
        s -= (RECENT_DAYS - (day - last_v).days) / 14
    last_t = used.get(t.key)
    if last_t and 0 <= (day - last_t).days < RECENT_DAYS:
        s -= (RECENT_DAYS - (day - last_t).days) / 7
    return s


def ranked(
    sport: str,
    kind: str | None,
    a: Athlete,
    day: date,
    used: dict[str, date],
    phase: str | None = None,
    max_stress: int = 5,
    missing: frozenset[str] = frozenset(),
    system: str | None = None,
) -> list[tuple[float, Template, int]]:
    """Variantes candidatas ordenadas de más a menos recomendable (si ninguna encaja, se relajan fase y nivel)."""
    pool = [t for t in TEMPLATES if t.sport == sport and (kind is None or t.kind == kind)
            and (system is None or t.system == system)]  # fmt: skip
    ok = [t for t in pool if eligible(t, a, phase, max_stress)] or [t for t in pool if eligible(t, a, relax=True)]
    options = [
        (score(t, vi, a, day, used, missing) - ti * 0.01 - vi * 0.001, t, vi)
        for ti, t in enumerate(ok)
        for vi in range(len(t.variants))
    ]
    return sorted(options, key=lambda o: -o[0])


def choose(
    kind: str,
    a: Athlete,
    day: date,
    used: dict[str, date],
    budget: float,
    phase: str | None = None,
    sport: str = RUN,
    max_stress: int = 5,
    missing: frozenset[str] = frozenset(),
) -> Prescription:
    """
    Elige y calcula la sesión de un tipo para un día, y la apunta en `used` (variedad).
    Se queda con la mejor variante que cabe en el presupuesto; si ninguna cabe, con la mejor.
    """
    options = ranked(sport, kind, a, day, used, phase, max_stress, missing)
    if not options:
        raise KeyError(f"No hay plantillas de {sport}/{kind}.")
    chosen = None
    for _, t, vi in options:
        p = instantiate(t, vi, a, budget, phase)
        if p.fits(budget):
            chosen = p
            break
    chosen = chosen or instantiate(options[0][1], options[0][2], a, budget, phase)
    used[chosen.key] = day
    used[chosen.template.key] = day
    return chosen


def recent_from_titles(rows: list[tuple[str, date]]) -> dict[str, date]:
    """Variantes y plantillas usadas (la fecha más reciente de cada una) a partir de (título, día)."""
    used: dict[str, date] = {}
    for title, day in rows:
        key = KEY_BY_TITLE.get(title)
        if key is None:
            continue
        for k in (key, key.partition(":")[0]):
            if k not in used or used[k] < day:
                used[k] = day
    return used


# ─── Descripción legible (herramientas de la IA y propuestas) ─────────────────


def _clock(seconds: float) -> str:
    s = round(seconds)
    return f"{s // 60}:{s % 60:02d}"


def _amount(b: Block) -> str:
    if b.distance_m:
        return (
            f"{round(b.distance_m)} m" if b.distance_m < 3000 or b.distance_m % 500 else f"{b.distance_m / 1000:g} km"
        )
    if b.duration_s:
        s = round(b.duration_s)
        if s < 60:
            return f"{s} s"
        if s % 60:
            return f"{s // 60} min {s % 60} s"
        return f"{s // 60} min" if s < 3600 else f"{s // 3600} h {s % 3600 // 60:02d} min"
    return ""


def _target_text(b: Block) -> str:
    target = b.target()
    if target is None:
        return ""
    metric, (lo, hi) = target
    if metric == "pace":
        return f"a {_clock(lo)}–{_clock(hi)}/km"
    unit = {"power": "W", "hr": "ppm", "cadence": "rpm"}[metric]
    return f"a {round(lo)}–{round(hi)} {unit}"


BLOCK_LABEL = {"warmup": "Calentamiento", "cooldown": "Vuelta a la calma", "recovery": "Recuperación"}


def describe(blocks: list[Block]) -> list[str]:
    """Bloques en texto, ej. «6 × 1000 m a 4:05–4:15/km · rec. 2:30»."""
    out = []
    for b in blocks:
        amount = _amount(b)
        if b.repeat > 1:
            amount = f"{b.repeat} × {amount}"
        parts = [BLOCK_LABEL.get(b.kind, ""), b.label, amount, _target_text(b)]
        text = " ".join(p for p in parts if p)
        if b.repeat > 1 and (b.recovery_duration_s or b.recovery_distance_m):
            rec = (_clock(b.recovery_duration_s) if b.recovery_duration_s
                   else _amount(Block("recovery", distance_m=b.recovery_distance_m)))  # fmt: skip
            text += f" · rec. {rec}"
        out.append(text[0].upper() + text[1:] if text else text)
    return out


# ─── La persona, desde la base de datos ──────────────────────────────────────

INJURY_WORDS = {
    "aquiles": ("aquiles", "aquíleo", "aquileo"),
    "gemelo": ("gemelo", "sóleo", "soleo", "pantorrilla"),
    "fascia": ("fascitis", "fascia", "planta del pie"),
    "tibia": ("periostitis", "tibia", "espinilla"),
    "rodilla": ("rodilla", "rótula", "rotula", "rotuliano", "cintilla", "menisco"),
    "cadera": ("cadera", "piriforme", "glúteo medio"),
    "isquio": ("isquio", "femoral"),
    "espalda": ("espalda", "lumbar", "hernia", "ciática", "ciatica"),
}
HEALED_WORDS = ("recuperad", "curad", "ya no", "superad", "hace años")
TAG_WORDS = {
    "series": ("series", "intervalos"),
    "cuestas": ("cuestas", "subidas"),
    "pista": ("pista",),
    "fartlek": ("fartlek",),
    "umbral": ("umbral", "tempo"),
    "larga": ("tiradas largas", "tirada larga", "larga"),
    "fuerza": ("fuerza", "gimnasio", "pesas"),
    "rodillo": ("rodillo",),
    "trail": ("trail", "montaña"),
}
DISLIKE = ("odio", "no me gusta", "no me gustan", "no soporto", "detesto", "aborrezco", "me aburre", "evito")
LIKE = ("me gusta", "me gustan", "me encanta", "me encantan", "disfruto", "prefiero")


def injury_tags(texts: list[str]) -> frozenset[str]:
    """Zonas lesionadas o con molestias según la ficha (se ignoran las que dicen estar curadas)."""
    found = set()
    for text in texts:
        low = text.lower()
        if any(w in low for w in HEALED_WORDS):
            continue
        found |= {tag for tag, words in INJURY_WORDS.items() if any(w in low for w in words)}
    return frozenset(found)


def preference_tags(texts: list[str]) -> tuple[frozenset[str], frozenset[str]]:
    """(le gusta, no le gusta) a partir de las frases de preferencias de la ficha."""
    likes, dislikes = set(), set()
    for text in texts:
        for sentence in re.split(r"[.;\n]", text.lower()):
            tags = {tag for tag, words in TAG_WORDS.items() if any(w in sentence for w in words)}
            if not tags:
                continue
            if any(w in sentence for w in DISLIKE):
                dislikes |= tags
            elif any(w in sentence for w in LIKE):
                likes |= tags
    return frozenset(likes), frozenset(dislikes - likes)


def level_for(km_week: float, vdot: float | None) -> int:
    """Nivel orientativo: 1 (< 20 km/semana o VDOT < 35), 3 (≥ 50 km y VDOT ≥ 50), 2 el resto."""
    if km_week < 20 or (vdot or 0) < 35:
        return 1
    return 3 if km_week >= 50 and (vdot or 0) >= 50 else 2


def athlete_for(session, user_id: int, today: date | None = None):  # noqa: ANN001 - Session (import diferido)
    """La persona para la biblioteca: ritmos, umbrales, FTP, nivel, lesiones y gustos de la ficha."""
    from app.services import coach
    from app.services import progress as prog
    from app.services.race_models import daniels_paces
    from app.services.test_results import active_test
    from app.services.training_plans import DEFAULT_VDOT, current_km_week
    from app.services.zones import effective_paces

    today = today or date.today()
    eff = effective_paces(session, user_id, today)
    vdot = eff["vdot"] if eff else None
    thr = prog.user_thresholds(session, user_id)
    ftp_test = active_test(session, user_id, "cycling", "ftp", today)
    memories = coach.memories(session, user_id)
    likes, dislikes = preference_tags([m.content for m in memories if m.category == "preferencias"])
    goal = _next_goal(session, user_id, today)
    race_pace = goal.target_time_s / (goal.distance_m / 1000) if goal and goal.target_time_s else None
    return Athlete(
        paces=eff["paces"] if eff else daniels_paces(DEFAULT_VDOT), race_pace_s_km=race_pace,
        race_distance_m=goal.distance_m if goal else None, lthr=thr.lthr,
        ftp=ftp_test.results.get("ftp") if ftp_test else None,
        level=level_for(current_km_week(session, user_id, today), vdot),
        injuries=injury_tags([m.content for m in memories if m.category == "lesiones"]),
        likes=likes, dislikes=dislikes,
    )  # fmt: skip


def _next_goal(session, user_id: int, today: date):  # noqa: ANN001, ANN202
    from sqlmodel import col, select

    from app.models import RaceGoal

    return session.exec(
        select(RaceGoal)
        .where(RaceGoal.user_id == user_id, RaceGoal.race_date >= today)
        .order_by(col(RaceGoal.race_date))
    ).first()


def used_for(session, user_id: int, today: date) -> dict[str, date]:  # noqa: ANN001
    """Plantillas usadas en las sesiones de las últimas 3 semanas (por su clave o, si no la tienen, por el título)."""
    from sqlmodel import select

    from app.models import PlannedSession

    rows = session.exec(select(PlannedSession.title, PlannedSession.day, PlannedSession.template_key).where(
        PlannedSession.user_id == user_id, PlannedSession.day >= today - timedelta(days=RECENT_DAYS),
        PlannedSession.day < today,
    )).all()  # fmt: skip
    keyed = {(t, d): k for t, d, k in rows if k}
    used = recent_from_titles([(t, d) for t, d, k in rows if not k])
    for (_, day), key in keyed.items():
        for k in (key, key.partition(":")[0]):
            if k not in used or used[k] < day:
                used[k] = day
    return used


# ─── Herramienta del entrenador IA ───────────────────────────────────────────

DEFAULT_KM = {"easy": 8.0, "long": 16.0, "progressive": 10.0, "technique": 7.0, "trail": 10.0}
DEFAULT_MIN = {"cycling": 60.0, "strength": 45.0}
SPORT_ALIASES = {"carrera": RUN, "correr": RUN, "bici": BIKE, "ciclismo": BIKE, "fuerza": GYM, "gimnasio": GYM}


def budget_for(sport: str, kind: str | None, a: Athlete, args: dict) -> float:
    if sport == RUN:
        if args.get("km"):
            return max(3.0, min(float(args["km"]), 45.0))
        if args.get("minutos"):
            return max(3.0, float(args["minutos"]) * 60 / _mid(a.paces["easy"]))
        return DEFAULT_KM.get(kind or "", 10.0)
    if args.get("minutos"):
        return max(15.0, min(float(args["minutos"]), 360.0))
    return 120.0 if sport == BIKE and kind == "long" else DEFAULT_MIN[sport]


def prescription_out(p: Prescription, used: dict[str, date] | None = None, today: date | None = None) -> dict:
    """Sesión calculada en el formato compacto que lee la IA."""
    t = p.template
    out = {
        "clave": p.key, "nombre": p.title, "deporte": t.sport, "tipo": t.kind,
        "sistema": SYSTEM_LABEL.get(t.system, t.system), "estres_1_5": t.stress, "objetivo": t.goal,
        "ejecucion": t.how, "km": p.km, "minutos": p.minutes, "bloques": describe(p.blocks) or None,
        "ejercicios": [exercise_line(e)[2:] for e in p.exercises] or None,
    }  # fmt: skip
    last = (used or {}).get(t.key)
    if last and today:
        out["hecha_hace_dias"] = (today - last).days
    return {k: v for k, v in out.items() if v is not None}


def tool_biblioteca(session, user_id: int, args: dict) -> tuple[str, dict]:  # noqa: ANN001
    """
    Herramienta `biblioteca_sesiones`: plantillas ya calculadas con los ritmos, la FC y el FTP de la
    persona, ordenadas por lo que más le conviene (variedad, fase, lesiones, gustos y estímulo que falta).
    """
    from app.services.coach_briefing import cached_briefing

    today = date.today()
    a = athlete_for(session, user_id, today)
    used = used_for(session, user_id, today)
    sport = SPORT_ALIASES.get(str(args.get("deporte") or RUN).lower(), str(args.get("deporte") or RUN).lower())
    if sport not in (RUN, BIKE, GYM):
        return "Biblioteca de sesiones", {"error": "Deporte no disponible: usa running, cycling o strength."}
    kind = args.get("tipo") or None
    if args.get("clave"):
        name = str(args["clave"]).partition(":")[0]
        t = BY_KEY.get(name)
        if t is None:
            return "Biblioteca de sesiones", {"error": f"No existe la plantilla {args['clave']}."}
        try:
            p = by_key(str(args["clave"]), a, budget_for(t.sport, t.kind, a, args), args.get("fase"))
        except KeyError:
            return "Biblioteca de sesiones", {"error": f"No existe la variante {args['clave']}."}
        return f"Sesión «{p.title}»", {"sesiones": [prescription_out(p, used, today)]}
    try:
        variety = cached_briefing(session, user_id, today).get("variedad") or {}
    except Exception:  # noqa: BLE001 - sin diagnóstico, la biblioteca funciona igual
        variety = {}
    missing = frozenset(MISSING_TOKENS[k] for k in variety.get("tipos_que_faltan", []) if k in MISSING_TOKENS)
    system = args.get("sistema") or None
    limit = max(1, min(int(args.get("limite") or 5), 8))
    options = ranked(sport, kind, a, today, used, args.get("fase"), missing=missing, system=system)
    sessions, seen = [], set()
    for _, t, vi in options:
        if t.key in seen:
            continue  # una variante por plantilla: la mejor
        p = instantiate(t, vi, a, budget_for(sport, t.kind, a, args), args.get("fase"))
        sessions.append(prescription_out(p, used, today))
        seen.add(t.key)
        if len(sessions) >= limit:
            break
    excluded = sorted({t.name for t in TEMPLATES if t.sport == sport and a.injuries & set(t.avoid)})
    data = {
        "sesiones": sessions,
        "nivel": a.level,
        "con_potencia": bool(a.ftp) if sport == BIKE else None,
        "descartadas_por_lesion": excluded or None,
        "nota": "Ordenadas de más a menos recomendable. Usa la «clave» para proponerlas.",
    }
    return "Biblioteca de sesiones", {k: v for k, v in data.items() if v is not None}
