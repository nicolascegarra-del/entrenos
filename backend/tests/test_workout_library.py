"""Biblioteca de sesiones: catálogo, cálculo con las zonas de la persona, variedad, lesiones, gustos y herramienta."""

import json
from datetime import date, timedelta

import pytest
from sqlmodel import Session

from app.models import CoachMemory, User
from app.services import ai_tools
from app.services import plan_generator as gen
from app.services import workout_library as lib
from app.services.race_models import daniels_paces

PACES = daniels_paces(45)
ATHLETE = lib.Athlete(paces=PACES, race_pace_s_km=290, race_distance_m=21_097.5, lthr=170, ftp=250, level=3)
DAY = date(2026, 3, 2)


def _budget(t: lib.Template) -> float:
    if t.sport == lib.RUN:
        return 16.0 if t.kind == "long" else 10.0
    return 90.0 if t.sport == lib.BIKE else 45.0


def test_catalogo_cuando_se_revisa_entonces_claves_unicas_y_unas_80_variantes():
    keys = [t.key for t in lib.TEMPLATES]
    assert len(keys) == len(set(keys))
    assert sum(len(t.variants) for t in lib.TEMPLATES) >= 80
    assert {t.sport for t in lib.TEMPLATES} == {"running", "cycling", "strength"}
    assert all(t.system in lib.SYSTEM_LABEL for t in lib.TEMPLATES)
    assert len(lib.KEY_BY_TITLE) == sum(len(t.variants) for t in lib.TEMPLATES)  # títulos únicos


@pytest.mark.parametrize("t", lib.TEMPLATES, ids=lambda t: t.key)
def test_cada_plantilla_cuando_se_calcula_entonces_cabe_y_tiene_contenido(t: lib.Template):
    for vi in range(len(t.variants)):
        p = lib.instantiate(t, vi, ATHLETE, _budget(t), "build")
        assert p.fits(_budget(t)), (p.key, p.km, p.minutes)
        if t.sport == lib.GYM:
            assert p.exercises and p.minutes and all(e["series"] for e in p.exercises)
        else:
            assert p.blocks and all((b.distance_m or b.duration_s) for b in p.blocks)
            assert all(len(line) > 3 for line in lib.describe(p.blocks))


def test_series_cuando_se_calculan_entonces_usan_sus_ritmos_de_daniels():
    vo2 = lib.by_key("vo2_series:0", ATHLETE, 10)
    assert vo2.blocks[1].pace == PACES["interval"] and vo2.blocks[1].repeat >= 3
    crucero = lib.by_key("umbral_crucero:1", ATHLETE, 12)
    assert crucero.blocks[1].pace == PACES["threshold"]
    assert lib.describe(vo2.blocks)[1].startswith(f"{vo2.blocks[1].repeat} × 1000 m a ")


def test_bici_cuando_hay_ftp_entonces_potencia_si_no_fc_y_si_no_sin_objetivo():
    with_ftp = lib.by_key("bici_umbral:0", ATHLETE, 75)
    assert with_ftp.blocks[1].power == (round(250 * 0.95), round(250 * 1.02))
    hr_only = lib.by_key("bici_umbral:0", lib.Athlete(paces=PACES, lthr=160), 75)
    assert hr_only.blocks[1].power is None and hr_only.blocks[1].hr == (157, 163)
    nothing = lib.by_key("bici_umbral:0", lib.Athlete(paces=PACES), 75)
    assert nothing.blocks[1].target() is None
    assert "W" in lib.describe(with_ftp.blocks)[1] and "ppm" in lib.describe(hr_only.blocks)[1]


def test_variedad_cuando_series_cada_semana_entonces_no_repite_variante_en_14_dias():
    used: dict[str, date] = {}
    picks = [lib.choose("intervals", ATHLETE, DAY + timedelta(weeks=w), used, 10, "build") for w in range(8)]
    last: dict[str, date] = {}
    for w, p in enumerate(picks):
        day = DAY + timedelta(weeks=w)
        assert p.key not in last or (day - last[p.key]).days >= 14
        last[p.key] = day
    assert len({p.template.key for p in picks[:3]}) == 3  # tres plantillas distintas seguidas


def test_lesion_cuando_aquiles_entonces_ni_cuestas_cortas_ni_pista():
    a = lib.Athlete(paces=PACES, level=3, injuries=frozenset({"aquiles"}))
    used: dict[str, date] = {}
    keys = {lib.choose("intervals", a, DAY + timedelta(days=7 * w), used, 10, "build").template.key for w in range(12)}
    assert not keys & {"cuestas_cortas", "cuestas_largas", "pista_velocidad", "cuestas_kenianas"}


def test_ficha_cuando_frases_entonces_lesiones_y_gustos():
    assert lib.injury_tags(["Tendinitis en el Aquiles derecho", "Rodilla operada hace años"]) == {"aquiles"}
    likes, dislikes = lib.preference_tags(["Odio las cuestas. Me encanta el fartlek", "Prefiero la pista"])
    assert dislikes == {"cuestas"} and likes == {"fartlek", "pista"}


def test_gustos_cuando_odia_cuestas_entonces_van_las_ultimas():
    a = lib.Athlete(paces=PACES, level=2, dislikes=frozenset({"cuestas"}), likes=frozenset({"fartlek"}))
    ranked = lib.ranked("running", "intervals", a, DAY, {}, "base")
    assert ranked[0][1].key == "fartlek"
    assert all("cuestas" in t.tags for _, t, _ in ranked[-4:])


def test_estimulo_que_falta_cuando_cuestas_entonces_primero():
    ranked = lib.ranked("running", None, ATHLETE, DAY, {}, "base", missing=frozenset({"cuestas"}))
    assert "cuestas" in ranked[0][1].tags


def test_nivel_y_fase_cuando_principiante_en_base_entonces_sin_plantillas_avanzadas():
    a = lib.Athlete(paces=PACES, level=1)
    keys = {t.key for _, t, _ in lib.ranked("running", "threshold", a, DAY, {}, "base")}
    assert "umbral_noruego" not in keys and "umbral_continuo" not in keys and "umbral_crucero" in keys
    assert lib.level_for(15, 50) == 1 and lib.level_for(35, 45) == 2 and lib.level_for(60, 55) == 3


def test_historial_cuando_titulos_guardados_entonces_variantes_usadas():
    title = lib.instantiate(lib.BY_KEY["vo2_billat"], 1, ATHLETE, 10).title
    used = lib.recent_from_titles([(title, DAY), ("Rodaje a mi aire", DAY)])
    assert used == {"vo2_billat:1": DAY, "vo2_billat": DAY}


def test_largas_con_bloques_cuando_10k_entonces_no_se_proponen():
    a = lib.Athlete(paces=PACES, level=3, race_distance_m=10_000)
    keys = {t.key for _, t, _ in lib.ranked("running", "long", a, DAY, {}, "peak")}
    assert "larga_bloques_maraton" not in keys and "larga_final_rapido" in keys


def _input(**kw) -> gen.PlanInput:
    start = date(2026, 1, 5)
    return gen.PlanInput(race_date=start + timedelta(weeks=15, days=6), distance_m=21_097.5, start=start,
                         weekdays=(1, 3, 5, 6), long_run_weekday=6, current_km_week=35, paces=PACES,
                         race_pace_s_km=290, level=2, **kw)  # fmt: skip


def test_plan_cuando_se_genera_entonces_variedad_y_cada_sesion_con_su_plantilla():
    weeks = gen.generate(_input())
    quality = [w for wk in weeks for w in wk.workouts if w.kind in ("threshold", "intervals")]
    assert all(w.template for wk in weeks for w in wk.workouts if w.kind != "race")
    assert len({w.title for w in quality}) >= 6
    last: dict[str, date] = {}
    for w in sorted((w for wk in weeks for w in wk.workouts if w.kind in ("threshold", "intervals", "race_pace")),
                    key=lambda w: w.day):  # fmt: skip
        t = lib.BY_KEY[w.template.partition(":")[0]]
        if t.stress >= 3 and w.template in last:
            assert (w.day - last[w.template]).days >= 14, w.template
        last[w.template] = w.day
    for wk in weeks:
        for w in wk.workouts:
            if w.template:
                assert lib.normalize_phase(wk.phase) in lib.BY_KEY[w.template.partition(":")[0]].phases


def test_plan_cuando_lesion_de_aquiles_entonces_sin_cuestas_cortas():
    weeks = gen.generate(_input(injuries=frozenset({"aquiles"})))
    assert not any(w.template and w.template.startswith(("cuestas", "pista")) for wk in weeks for w in wk.workouts)


def test_plan_cuando_historial_reciente_entonces_no_repite_lo_ultimo():
    first = next(w for wk in gen.generate(_input()) for w in wk.workouts if w.kind == "threshold")
    again = next(w for wk in gen.generate(_input(recent=((first.template, date(2026, 1, 2)),
                                                        (first.template.partition(":")[0], date(2026, 1, 2)))))
                 for w in wk.workouts if w.kind == "threshold")  # fmt: skip
    assert again.template != first.template


# ─── Herramienta del entrenador ──────────────────────────────────────────────


def _tool(session: Session, user: User, **args) -> dict:
    _, text = ai_tools.execute(session, user.id, "biblioteca_sesiones", args)
    return json.loads(text)


def test_herramienta_cuando_series_entonces_sesiones_calculadas(session: Session, user: User):
    data = _tool(session, user, deporte="running", tipo="intervals", km=10, limite=3)
    assert len(data["sesiones"]) == 3 and all(s["bloques"] and s["clave"] for s in data["sesiones"])
    assert len({s["clave"].partition(":")[0] for s in data["sesiones"]}) == 3


def test_herramienta_cuando_clave_concreta_y_fuerza_entonces_ejercicios(session: Session, user: User):
    data = _tool(session, user, clave="prevencion_aquiles")
    assert data["sesiones"][0]["ejercicios"][0].startswith("Excéntrico de talón")
    assert "error" in _tool(session, user, clave="no_existe")
    assert "error" in _tool(session, user, deporte="natacion")


def test_herramienta_cuando_lesion_en_ficha_entonces_las_descarta(session: Session, user: User):
    session.add(CoachMemory(user_id=user.id, category="lesiones", content="Molestias en el tendón de Aquiles"))
    session.commit()
    data = _tool(session, user, deporte="running", tipo="intervals", limite=8)
    assert "Cuestas cortas" in data["descartadas_por_lesion"]
    assert not any(s["clave"].startswith("cuestas_cortas") for s in data["sesiones"])


def test_herramienta_cuando_bici_sin_ftp_entonces_lo_dice(session: Session, user: User):
    data = _tool(session, user, deporte="cycling", tipo="threshold")
    assert data["con_potencia"] is False and data["sesiones"]
