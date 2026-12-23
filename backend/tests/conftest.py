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
    monkeypatch.setenv("MIN_NOTICE_MINUTES", "60")
    monkeypatch.setenv("SLOT_STEP_MINUTES", "10")
    monkeypatch.setenv("BOOKING_HORIZON_DAYS", "14")
    get_settings.cache_clear()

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

    appointment = Appointment(
        phone=phone,
        client_name="Maria Rossi",
        service_id=service.id,
        start_at=start,
        end_at=start + timedelta(minutes=service.duration_minutes),
        status="confirmed",
    )
    db.add(appointment)
    db.commit()
    db.refresh(appointment)
    return appointment
