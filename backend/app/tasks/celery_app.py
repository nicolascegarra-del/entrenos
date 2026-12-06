from celery import Celery
from celery.schedules import crontab
from celery.signals import setup_logging as celery_setup_logging

from app.core.config import get_settings
from app.core.logging import setup_logging
from app.services.sync_schedule import TICK_MIN

celery_app = Celery(
    "entrenos",
    broker=get_settings().redis_url,
    backend=get_settings().redis_url,
    include=[
        "app.tasks.sync",
        "app.tasks.garmin_connect",
        "app.tasks.email",
        "app.tasks.heartbeat",
        "app.tasks.housekeeping",
        "app.tasks.plans",
        "app.tasks.notifications",
        "app.tasks.sources",
        "app.tasks.devices",
        "app.tasks.ai",
        "app.tasks.workouts",
        "app.tasks.coach",
        "app.tasks.oura",
        "app.tasks.social",
        "app.tasks.segments",
    ],
)
celery_app.conf.update(
    timezone="UTC",
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    beat_schedule={
        # Comprueba cada TICK_MIN minutos a quién le toca según el intervalo elegido en Ajustes.
        "garmin-sync-tick": {"task": "garmin.sync_all", "schedule": TICK_MIN * 60},
        # Latido para Admin → Sistema: demuestra que beat programa y el worker ejecuta.
        "heartbeat": {"task": "system.heartbeat", "schedule": 60},
        # Cuentas sin confirmar (48 h) y cuentas Básicas inactivas (aviso y borrado).
        "accounts-housekeeping": {"task": "accounts.housekeeping", "schedule": 24 * 3600},
        # Adaptación semanal de los planes de entrenamiento (actúa una vez por semana y plan).
        "plans-adapt": {"task": "plans.adapt_due", "schedule": 6 * 3600},
        # Notificación «hoy toca…» a la hora que elige cada persona.
        "notifications-daily": {"task": "notifications.daily", "schedule": 15 * 60},
        # Otras conexiones: se revisan cada 15 min y se sincroniza a quien le toque según su intervalo
        # (Ajustes → Conexiones, general para todas). Health Connect llega solo por webhook.
        "coros-sync": {"task": "coros.sync_all", "schedule": 15 * 60},
        # Sesiones de los próximos 7 días a Garmin (quien tenga el envío automático activado).
        "garmin-workouts": {"task": "garmin.send_workouts_all", "schedule": 6 * 3600},
        # COROS por la conexión oficial (límite de 50 .FIT al día): actividades de hoy y ayer.
        "coros-official-sync": {"task": "coros.official_sync_all", "schedule": 15 * 60},
        # Revisión semanal con el entrenador IA (el domingo desde las 18:00 locales).
        "coach-weekly": {"task": "coach.weekly_tick", "schedule": 3600},
        # Chequeo de la mañana: tras la primera sincronización del día o, si no hay, a las 9:00 locales.
        "coach-morning": {"task": "coach.morning_tick", "schedule": 15 * 60},
        # Anillo Oura: últimos 3 días (los webhooks traen el resto al momento) y suscripciones a webhooks.
        "oura-sync": {"task": "oura.sync_recent", "schedule": 15 * 60},
        "oura-subscriptions": {"task": "oura.ensure_subscriptions", "schedule": 24 * 3600},
        # Suunto, Amazfit (Zepp) y Xiaomi por la cuenta de su marca (APIs no oficiales).
        "devices-sync": {"task": "devices.sync_all", "schedule": 15 * 60},
        # Amigos: cierre de duelos vencidos (ganador o empate) y avisos cuando te adelantan en un duelo.
        "social-close-duels": {"task": "social.close_duels", "schedule": 3600},
        "social-duel-overtakes": {"task": "social.duel_overtakes", "schedule": 3600},
        "segments-close-challenges": {"task": "segments.close_challenges", "schedule": 3600},
        "segments-close-week": {"task": "segments.close_week", "schedule": crontab(hour=19, minute=0, day_of_week=0)},
        "segments-popular": {"task": "segments.popular", "schedule": crontab(hour=4, minute=30, day_of_week=1)},
    },
)


@celery_setup_logging.connect
def _configure_logging(**_: object) -> None:
    """Sustituye el logging de Celery por el estructurado de la app (JSON en producción)."""
    setup_logging("worker")
