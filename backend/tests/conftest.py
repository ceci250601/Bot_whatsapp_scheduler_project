from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import Base, configure_engine
from app.models import Appointment, Conversation, Message, Service, WorkingHour
from app.seed import seed_if_empty

ROME = ZoneInfo("Europe/Rome")
# Mercoledì 23 dicembre 2026, 08:00 — prima dell'apertura, così gli slot del mattino restano prenotabili
FROZEN_NOW = datetime(2026, 12, 23, 8, 0, tzinfo=ROME)


@pytest.fixture()
def db(tmp_path, monkeypatch) -> Session:
    db_path = tmp_path / "test.db"
    url = f"sqlite:///{db_path}"
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("WHATSAPP_MODE", "demo")
    monkeypatch.setenv("META_VERIFY_TOKEN", "test-verify-token")
    monkeypatch.setenv("META_APP_SECRET", "")
    monkeypatch.delenv("TWILIO_ACCOUNT_SID", raising=False)
    monkeypatch.delenv("TWILIO_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("TWILIO_REMINDER_CONTENT_SID", raising=False)
    monkeypatch.setenv("TWILIO_REMINDER_CONTENT_VARIABLES", '{"1":"date","2":"time"}')
    monkeypatch.setenv("MIN_NOTICE_MINUTES", "60")
    monkeypatch.setenv("SLOT_STEP_MINUTES", "10")
    monkeypatch.setenv("BOOKING_HORIZON_DAYS", "14")
    monkeypatch.setenv("PRIVACY_MINIMAL_DB", "false")
    monkeypatch.setenv("PRIVACY_HASH_PEPPER", "test-pepper")
    monkeypatch.setenv("GOOGLE_CALENDAR_ENABLED", "false")
    monkeypatch.setenv("GOOGLE_CALENDAR_ADAPTER", "memory")
    monkeypatch.setenv("REMINDERS_ENABLED", "false")
    monkeypatch.setenv("REMINDER_HOURS_BEFORE", "20")
    monkeypatch.setenv("REMINDER_CHECK_INTERVAL_SECONDS", "300")
    monkeypatch.setenv("WHATSAPP_REMINDER_TEMPLATE_NAME", "")
    monkeypatch.setenv("WHATSAPP_REMINDER_TEMPLATE_LANG", "it")
    monkeypatch.setenv("CALENDAR_LINK_ENABLED", "true")
    monkeypatch.setenv("PUBLIC_BASE_URL", "")
    monkeypatch.setenv("STUDIO_ADDRESS", "")
    monkeypatch.setenv("CALENDAR_ALERT_HOURS_BEFORE", "24")
    monkeypatch.setenv("CALENDAR_LINK_SECRET", "test-calendar-secret")
    get_settings.cache_clear()
    # I test HTTP usano date fisse (es. 2026-12-24): senza orologio congelato
    # falliscono appena la data reale supera FROZEN_NOW.
    frozen = lambda: FROZEN_NOW
    for target in (
        "app.timeutils.now_local",
        "app.conversation.engine.now_local",
        "app.scheduling.booking.now_local",
        "app.scheduling.slots.now_local",
        "app.scheduling.availability.now_local",
        "app.api.studio.now_local",
        "app.reminders.now_local",
        "app.reminder_scheduler.now_local",
    ):
        monkeypatch.setattr(target, frozen)
    from app.calendar.factory import reset_calendar_client
    from app.privacy import clear_sessions

    reset_calendar_client()
    clear_sessions()
    from app.reminder_scheduler import reset_reminder_scheduler

    reset_reminder_scheduler()

    configure_engine(url)
    from app import database

    Base.metadata.drop_all(bind=database.engine)
    Base.metadata.create_all(bind=database.engine)
    session = database.SessionLocal()
    seed_if_empty(session)
    try:
        yield session
    finally:
        session.close()
        get_settings.cache_clear()


@pytest.fixture()
def client(db: Session) -> TestClient:
    from app.database import get_db
    from app.main import app

    def _override():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = _override
    with TestClient(app) as test_client:
        registered = test_client.post(
            "/api/auth/register",
            json={
                "nome": "Giulia",
                "cognome": "Bianchi",
                "email": "studio@example.com",
                "password": "password123",
                "phone": "3331234567",
            },
        )
        assert registered.status_code == 200, registered.text
        logged = test_client.post(
            "/api/auth/login",
            json={"email": "studio@example.com", "password": "password123"},
        )
        assert logged.status_code == 200, logged.text
        test_client.headers["Authorization"] = f"Bearer {logged.json()['token']}"
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture()
def plantare(db: Session) -> Service:
    return db.query(Service).filter(Service.short_name == "Plantare").one()


@pytest.fixture()
def facciale(db: Session) -> Service:
    return db.query(Service).filter(Service.short_name == "Facciale").one()


def make_appointment(db: Session, service: Service, start: datetime, phone: str = "393331110000") -> Appointment:
    from datetime import timedelta

    from app.privacy import display_code_for_hash, hash_phone

    appointment = Appointment(
        phone=phone,
        phone_hash=hash_phone(phone),
        display_code=display_code_for_hash(hash_phone(phone)),
        client_name="Maria Rossi",
        service_id=service.id,
        service_name=service.name,
        start_at=start,
        end_at=start + timedelta(minutes=service.duration_minutes),
        status="confirmed",
    )
    db.add(appointment)
    db.commit()
    db.refresh(appointment)
    return appointment
