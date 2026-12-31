import logging
import time as time_module

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.exc import OperationalError

from app.api.calendar import router as calendar_router
from app.api.studio import router as studio_router
from app.api.twilio import router as twilio_router
from app.api.webhook import router as webhook_router
from app.config import get_settings
from app.database import Base, SessionLocal, engine
from app.models import *  # noqa: F401,F403
from app.reminder_scheduler import start_reminder_scheduler, stop_reminder_scheduler
from app.schema_migrate import ensure_schema
from app.demo_contacts import purge_seeded_demo_contacts
from app.seed import seed_if_empty

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)
settings = get_settings()

app = FastAPI(title="Bot WhatsApp Studio Riflessologia", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list or ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(webhook_router)
app.include_router(twilio_router)
app.include_router(studio_router)
app.include_router(calendar_router)


def init_db(retries: int = 20) -> None:
    last_error: Exception | None = None
    for attempt in range(retries):
        try:
            Base.metadata.create_all(bind=engine)
            ensure_schema(engine)
            db = SessionLocal()
            try:
                seed_if_empty(db)
                purge_seeded_demo_contacts(db)
            finally:
                db.close()
            return
        except OperationalError as exc:
            last_error = exc
            logger.warning("Database non pronto (tentativo %s/%s)", attempt + 1, retries)
            time_module.sleep(1.5)
    raise RuntimeError("Impossibile inizializzare il database") from last_error


INSECURE_DEFAULTS = {
    "PRIVACY_HASH_PEPPER": {
        "cambia-questo-pepper-in-produzione",
        "CHANGE_ME_GENERATE_SECURE_RANDOM_VALUE",
    },
    "META_VERIFY_TOKEN": {
        "riflessologia-verify-token",
        "CHANGE_ME_IN_PRODUCTION",
    },
}


def warn_insecure_defaults() -> list[str]:
    """Avvisa se restano i valori di sviluppo. Non blocca l'avvio locale."""
    settings = get_settings()
    warnings: list[str] = []
    if settings.privacy_hash_pepper in INSECURE_DEFAULTS["PRIVACY_HASH_PEPPER"]:
        warnings.append("PRIVACY_HASH_PEPPER usa ancora il valore di sviluppo")
    if settings.meta_verify_token in INSECURE_DEFAULTS["META_VERIFY_TOKEN"]:
        warnings.append("META_VERIFY_TOKEN usa ancora il valore di sviluppo")
    if "scheduler:scheduler@" in (settings.database_url or "") or settings.database_url.endswith("://scheduler:scheduler@db:5432/scheduler"):
        warnings.append("POSTGRES_PASSWORD usa ancora il valore di sviluppo")
    for message in warnings:
        logger.warning("Configurazione non sicura per la produzione: %s. Cambiala nel file .env.", message)
    return warnings


@app.on_event("startup")
def on_startup() -> None:
    warn_insecure_defaults()
    init_db()
    start_reminder_scheduler()


@app.on_event("shutdown")
def on_shutdown() -> None:
    stop_reminder_scheduler()


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "mode": get_settings().whatsapp_mode}
