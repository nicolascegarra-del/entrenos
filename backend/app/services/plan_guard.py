"""
Barreras de seguridad para las sesiones que propone el entrenador IA.

Antes de guardar una propuesta se comprueba con lo que ya hay en el calendario: subida de volumen
semanal ≤ 15 % sobre la media de 4 semanas, ACWR ≤ 1,3 para añadir calidad, como mucho 2 sesiones de
calidad además de la tirada larga, nunca dos días duros seguidos, tirada larga ≤ 35 % de la semana,
nada duro con el semáforo en rojo o en modo descanso, días de entrenamiento del plan y lesiones de la
ficha. Lo que no cumple vuelve como avisos para que la IA ajuste la propuesta (o la mantenga
explicando por qué, y entonces la persona ve los avisos).
"""

from dataclasses import dataclass
from datetime import date, timedelta

MAX_WEEKLY_RISE = 0.15
MAX_ACWR = 1.3
MAX_QUALITY = 2  # además de la tirada larga
MAX_LONG_SHARE = 0.35
HARD = 3  # estrés a partir del cual la sesión cuenta como dura
KIND_STRESS = {"easy": 1, "recovery": 1, "long": 3, "threshold": 3, "intervals": 4, "race_pace": 3, "race": 5,
               "test": 4, "progressive": 2, "technique": 1, "trail": 3, "tempo": 3, "neuromuscular": 3,
               "strength": 2, "core": 1, "mobility": 1, "prevention": 1}  # fmt: skip
WEEKDAYS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
EASY_PACE_S_KM = 360  # para pasar a km los bloques por tiempo de las sesiones ya guardadas


@dataclass(frozen=True)
class Item:
    """Sesión (propuesta o ya en el calendario) reducida a lo que importa para las reglas."""

    day: date
    sport: str
    kind: str
    km: float = 0.0
    stress: int = 2
    new: bool = False
    avoid: tuple[str, ...] = ()  # lesiones con las que no conviene (de la plantilla)
    title: str = ""


@dataclass(frozen=True)
class Context:
    baseline_km_week: float = 0.0
    acwr: float | None = None
    red_light: bool = False
    rest_mode: bool = False
    weekdays: frozenset[int] | None = None
    injuries: frozenset[str] = frozenset()
    today: date | None = None


def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _ddmm(d: date) -> str:
    return d.strftime("%d/%m")


def _quality(i: Item) -> bool:
    return i.stress >= HARD and i.kind != "long"


def check(new: list[Item], existing: list[Item], ctx: Context) -> list[str]:
    """Avisos (vacío si todo cumple) para las sesiones `new` junto a las ya guardadas `existing`."""
    warnings: list[str] = []
    every = sorted([*existing, *new], key=lambda i: i.day)
    today = ctx.today or date.today()
    for i in new:
        if ctx.injuries & set(i.avoid):
            zones = ", ".join(sorted(ctx.injuries & set(i.avoid)))
            warnings.append(f"«{i.title}» no conviene con tu lesión ({zones}): elige otra plantilla.")
        if (ctx.red_light or ctx.rest_mode) and i.stress >= HARD and (i.day - today).days <= 2:
            why = "estás en modo descanso" if ctx.rest_mode else "el semáforo de recuperación está en rojo"
            warnings.append(f"«{i.title}» del {_ddmm(i.day)} es dura y {why}: deja 48 h suaves.")
        if ctx.weekdays is not None and i.day.weekday() not in ctx.weekdays and i.stress >= 1:
            warnings.append(f"El {WEEKDAYS[i.day.weekday()]} {_ddmm(i.day)} no está entre sus días de entrenamiento.")
    if ctx.acwr is not None and ctx.acwr > MAX_ACWR and any(i.stress >= HARD for i in new):
        warnings.append(f"Su carga reciente ya es {ctx.acwr:.2f} veces la habitual (ACWR > 1,3): no añadas sesiones "
                        "duras hasta que baje.")  # fmt: skip
    for monday in sorted({_monday(i.day) for i in new}):
        week = [i for i in every if _monday(i.day) == monday]
        km = sum(i.km for i in week if i.sport == "running")
        if ctx.baseline_km_week >= 5 and km > ctx.baseline_km_week * (1 + MAX_WEEKLY_RISE) + 1:
            rise = round((km / ctx.baseline_km_week - 1) * 100)
            warnings.append(f"La semana del {_ddmm(monday)} sube a {km:.0f} km de carrera: un {rise} % más que su "
                            f"media de 4 semanas ({ctx.baseline_km_week:.0f} km). Máximo +15 %.")  # fmt: skip
        quality = [i for i in week if _quality(i)]
        if len(quality) > MAX_QUALITY:
            warnings.append(f"La semana del {_ddmm(monday)} tendría {len(quality)} sesiones de calidad además de la "
                            "tirada larga: como mucho 2 (80/20).")  # fmt: skip
        longs = [i for i in week if i.kind == "long" and i.sport == "running" and i.new]  # solo la que se propone
        if longs and km >= 20 and max(i.km for i in longs) > km * MAX_LONG_SHARE:
            share = round(max(i.km for i in longs) / km * 100)
            warnings.append(f"La tirada larga de la semana del {_ddmm(monday)} sería el {share} % del volumen: "
                            "máximo 35 %.")  # fmt: skip
    hard = [i for i in every if i.stress >= HARD]
    for a, b in zip(hard, hard[1:], strict=False):
        if (b.day - a.day).days == 1 and (a.new or b.new):
            warnings.append(f"Dos días duros seguidos ({_ddmm(a.day)} y {_ddmm(b.day)}): deja un día suave entre "
                            "medias.")  # fmt: skip
    return list(dict.fromkeys(warnings))


# ─── Con la base de datos ────────────────────────────────────────────────────


def session_km(planned, blocks) -> float:  # noqa: ANN001 - PlannedSession y sus PlannedBlock
    """Km aproximados de una sesión guardada (bloques por distancia o, si son por tiempo, a ritmo suave)."""
    from app.services.plan_steps import sport_family

    if sport_family(planned.sport) != "running":
        return 0.0
    total = 0.0
    for b in blocks:
        rep = b.distance_m / 1000 if b.distance_m else (b.duration_s or 0) / EASY_PACE_S_KM
        total += rep * (b.repeat or 1)
    return round(total, 1)


def context_for(session, user_id: int, today: date) -> Context:  # noqa: ANN001
    from app.services import coach
    from app.services import workout_library as lib
    from app.services.coach_briefing import cached_briefing
    from app.services.training_plans import active_plan, current_km_week

    try:
        d = cached_briefing(session, user_id, today)
    except Exception:  # noqa: BLE001 - sin diagnóstico se comprueba lo demás
        d = {}
    rec = d.get("recuperacion") or {}
    plan = active_plan(session, user_id)
    lesiones = [m.content for m in coach.memories(session, user_id) if m.category == "lesiones"]
    return Context(
        baseline_km_week=current_km_week(session, user_id, today), acwr=(d.get("carga") or {}).get("acwr"),
        red_light=rec.get("semaforo") == "rojo", rest_mode=bool(rec.get("modo_descanso")),
        weekdays=frozenset(plan.weekdays) if plan else None, injuries=lib.injury_tags(lesiones), today=today,
    )  # fmt: skip


def existing_items(session, user_id: int, start: date, end: date, exclude: set[int]) -> list[Item]:  # noqa: ANN001
    """Sesiones ya guardadas entre `start` y `end` (sin las que la propuesta borra o sustituye)."""
    from sqlmodel import col, select

    from app.models import PlannedBlock, PlannedSession
    from app.services.plan_steps import sport_family

    rows = session.exec(select(PlannedSession).where(
        PlannedSession.user_id == user_id, PlannedSession.day >= start, PlannedSession.day <= end,
    )).all()  # fmt: skip
    rows = [r for r in rows if r.id not in exclude]
    blocks: dict[int, list] = {}
    if rows:
        for b in session.exec(select(PlannedBlock).where(col(PlannedBlock.session_id).in_([r.id for r in rows]))):
            blocks.setdefault(b.session_id, []).append(b)
    return [
        Item(day=r.day, sport=sport_family(r.sport), kind=r.session_kind or "easy",
             km=session_km(r, blocks.get(r.id, [])), stress=KIND_STRESS.get(r.session_kind or "", 2), title=r.title)
        for r in rows
    ]  # fmt: skip


def check_for_user(session, user_id: int, new: list[Item], exclude: set[int], today: date) -> list[str]:  # noqa: ANN001
    if not new:
        return []
    start = _monday(min(i.day for i in new)) - timedelta(days=1)
    end = _monday(max(i.day for i in new)) + timedelta(days=7)
    return check(new, existing_items(session, user_id, start, end, exclude), context_for(session, user_id, today))
