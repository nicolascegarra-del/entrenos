"""Diagnóstico del entrenador: semáforo, carga, intensidad, variedad, objetivo, señales y datos que faltan."""

from datetime import UTC, date, datetime, time, timedelta

from sqlmodel import Session

from app.models import Activity, DailyMetric, HealthTag, PlannedSession, RaceGoal, User
from app.services import coach_briefing as cb

TODAY = date(2026, 11, 20)


def _run(session: Session, user: User, day: date, minutes: float = 50, km: float = 10, hr: float = 145,
         zones: tuple = (300, 2400, 200, 0, 0), **metrics) -> Activity:  # fmt: skip
    a = Activity(user_id=user.id, sport="running", name="Rodaje", duration_s=minutes * 60, distance_m=km * 1000,
                 avg_hr=hr, max_hr=hr + 25, start_time=datetime.combine(day, time(8), tzinfo=UTC),
                 metrics={f"hr_zone_{i + 1}_s": z for i, z in enumerate(zones)} | metrics)  # fmt: skip
    session.add(a)
    session.commit()
    session.refresh(a)
    return a


def _nights(session: Session, user: User, hrv: float, rhr: float, sleep_h: float, days: int = 40) -> None:
    for i in range(days, 0, -1):
        day = TODAY - timedelta(days=i)
        wobble = (i % 3 - 1) * 2
        metrics = {"hrv_last_night": hrv + wobble, "resting_hr": rhr + wobble / 2, "sleep_seconds": sleep_h * 3600}
        session.add(DailyMetric(user_id=user.id, day=day, metrics=metrics))
    session.commit()


def test_semaforo_cuando_hrv_baja_y_poco_sueno_entonces_rojo_con_motivos(session: Session, user: User):
    _nights(session, user, hrv=60, rhr=48, sleep_h=7.5)
    session.add(DailyMetric(user_id=user.id, day=TODAY, metrics={"hrv_last_night": 40, "resting_hr": 56,
                                                                 "sleep_seconds": 4.5 * 3600}))  # fmt: skip
    session.commit()
    d = cb.briefing(session, user.id, TODAY)
    rec = d["recuperacion"]
    assert rec["semaforo"] == "rojo"
    assert rec["hrv_last_night"]["z"] < -1.5 and rec["hrv_last_night"]["desviacion_pct"] < -25
    assert any("HRV" in m for m in rec["motivos"]) and any("sueño" in m for m in rec["motivos"])
    assert d["senales"][0]["severidad"] == "alta"
    text = cb.format_briefing(d)
    assert "SEMÁFORO ROJO" in text and "DIAGNÓSTICO DEL ENTRENADOR" in text


def test_semaforo_cuando_todo_normal_entonces_verde(session: Session, user: User):
    _nights(session, user, hrv=60, rhr=48, sleep_h=7.5)
    session.add(DailyMetric(user_id=user.id, day=TODAY, metrics={"hrv_last_night": 61, "resting_hr": 48,
                                                                 "sleep_seconds": 7.6 * 3600}))  # fmt: skip
    session.commit()
    assert cb.briefing(session, user.id, TODAY)["recuperacion"]["semaforo"] == "verde"


def test_semaforo_cuando_etiqueta_de_enfermedad_entonces_al_menos_ambar(session: Session, user: User):
    session.add(HealthTag(user_id=user.id, source="oura", external_id="1", day=TODAY, label="Enfermedad"))
    session.commit()
    d = cb.briefing(session, user.id, TODAY)
    assert d["recuperacion"]["semaforo"] in ("ámbar", "rojo") and "Enfermedad" in d["recuperacion"]["etiquetas"]


def test_carga_cuando_semana_mucho_mas_dura_entonces_acwr_y_subida(session: Session, user: User):
    for i in range(35, 7, -2):
        _run(session, user, TODAY - timedelta(days=i), minutes=40, km=8)
    for i in range(7, 0, -1):
        _run(session, user, TODAY - timedelta(days=i), minutes=90, km=17, hr=158)
    d = cb.briefing(session, user.id, TODAY)
    load = d["carga"]
    assert load["acwr"] > 1.3 and load["subida_semanal_pct"] > 50
    assert load["monotonia"] is not None
    assert any("ACWR" in s["texto"] or "sube" in s["texto"] for s in d["senales"])


def test_intensidad_cuando_casi_todo_en_z3_entonces_avisa_zona_media(session: Session, user: User):
    for i in range(1, 20, 2):
        _run(session, user, TODAY - timedelta(days=i), zones=(100, 600, 2200, 100, 0))
    it = cb.briefing(session, user.id, TODAY)["intensidad"]
    assert it["moderada_pct"] > 60 and it["desvio"] == "demasiado en zona media"


def test_variedad_cuando_solo_rodajes_entonces_faltan_estimulos(session: Session, user: User):
    for i in range(1, 40, 2):
        _run(session, user, TODAY - timedelta(days=i))
    v = cb.briefing(session, user.id, TODAY)["variedad"]
    assert v["sesiones_21d"] == {"rodaje": 10}
    faltan = " ".join(v["estimulos_que_faltan"])
    assert "tirada larga" in faltan and "series de VO2max" in faltan and "fuerza" in faltan


def test_variedad_cuando_sesion_del_plan_entonces_usa_su_tipo(session: Session, user: User):
    a = _run(session, user, TODAY - timedelta(days=2))
    session.add(PlannedSession(user_id=user.id, day=a.start_time.date(), sport="running", title="Series",
                               activity_id=a.id, session_kind="intervals"))  # fmt: skip
    session.commit()
    assert cb.briefing(session, user.id, TODAY)["variedad"]["sesiones_21d"] == {"series": 1}


def test_clasificar_cuando_zonas_altas_o_larga_entonces_tipo():
    def act(minutes, zones, sport="running"):
        return Activity(user_id=1, sport=sport, duration_s=minutes * 60, distance_m=10000, start_time=datetime.now(UTC),
                        metrics={f"hr_zone_{i + 1}_s": z for i, z in enumerate(zones)})  # fmt: skip

    assert cb.classify(act(60, (600, 1800, 600, 500, 100))) == "intervals"
    assert cb.classify(act(60, (600, 1800, 1200, 0, 0))) == "threshold"
    assert cb.classify(act(110, (600, 5400, 600, 0, 0))) == "long"
    assert cb.classify(act(45, (0, 0, 0, 0, 0), "strength_training")) == "strength"


def test_objetivo_cuando_carrera_en_6_semanas_entonces_fase_y_prevision(session: Session, user: User):
    _run(session, user, TODAY - timedelta(days=10), minutes=50, km=10, best_10k=50 * 60)
    session.add(RaceGoal(user_id=user.id, name="Media de Valencia", race_date=TODAY + timedelta(days=42),
                         distance_m=21097.5, target_time_s=95 * 60))  # fmt: skip
    session.commit()
    g = cb.briefing(session, user.id, TODAY)["objetivo"]
    assert g["dias"] == 42 and g["fase"] == "pico"
    assert g["prevision_por_nivel"].startswith("1:5") and g["llega"] == "no por ahora"


def test_fase_por_semanas_que_faltan():
    assert cb.phase_for(150, 42195) == "base"
    assert cb.phase_for(70, 42195) == "desarrollo"
    assert cb.phase_for(30, 42195) == "pico"
    assert cb.phase_for(10, 42195) == "afinado"
    assert cb.phase_for(10, 10000) == "pico"


def test_faltan_cuando_sin_datos_entonces_lo_dice_y_no_falla(session: Session, user: User):
    d = cb.briefing(session, user.id, TODAY)
    assert d["recuperacion"]["semaforo"] == "verde" and d["carga"] == {}
    assert "sin HRV reciente" in d["faltan"] and "sin actividades sincronizadas" in d["faltan"]
    assert "Datos que faltan" in cb.format_briefing(d)


def test_foster_monotonia_y_strain():
    assert cb.foster([50, 50, 50, 50, 50, 50, 50]) == (10.0, 3500)
    monotony, strain = cb.foster([100, 0, 60, 0, 120, 0, 40])
    assert monotony < 1.5 and strain < 500
    assert cb.foster([0] * 7) == (None, None)
