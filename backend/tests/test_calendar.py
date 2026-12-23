from datetime import datetime

from app.calendar.factory import memory_calendar, reset_calendar_client
from app.config import get_settings
from app.models import Appointment
from app.scheduling.booking import BookingError, cancel_appointment, create_appointment, reschedule_appointment
from app.scheduling.slots import available_slots
from tests.conftest import FROZEN_NOW, ROME


def _enable_calendar(monkeypatch):
    monkeypatch.setenv("GOOGLE_CALENDAR_ENABLED", "true")
    monkeypatch.setenv("GOOGLE_CALENDAR_ADAPTER", "memory")
    monkeypatch.setenv("PRIVACY_MINIMAL_DB", "true")
    monkeypatch.setenv("PRIVACY_HASH_PEPPER", "test-pepper")
    get_settings.cache_clear()
    reset_calendar_client()


def test_calendar_busy_blocks_slots(db, plantare, monkeypatch):
    _enable_calendar(monkeypatch)
    calendar = memory_calendar()
    calendar.add_manual_block(
        datetime(2026, 12, 24, 10, 0, tzinfo=ROME),
        datetime(2026, 12, 24, 11, 0, tzinfo=ROME),
        summary="Impegno personale",
    )
    slots = available_slots(db, plantare, datetime(2026, 12, 24, tzinfo=ROME).date(), now=FROZEN_NOW)
    assert datetime(2026, 12, 24, 10, 0, tzinfo=ROME) not in slots
    assert datetime(2026, 12, 24, 9, 0, tzinfo=ROME) in slots


def test_booking_creates_calendar_event_with_client_data(db, plantare, monkeypatch):
    _enable_calendar(monkeypatch)
    appointment = create_appointment(
        db,
        phone="393338880001",
        client_name="Laura Blu",
        service_id=plantare.id,
        start_at=datetime(2026, 12, 24, 9, 0, tzinfo=ROME),
        now=FROZEN_NOW,
    )
    assert appointment.google_event_id
    event = memory_calendar().events[appointment.google_event_id]
    assert "Laura Blu" in event["summary"]
    assert "Laura Blu" in event["description"]
    assert "393338880001" in event["description"]
    stored = db.get(Appointment, appointment.id)
    assert stored.client_name.startswith("Cliente #")
    assert "Laura Blu" not in stored.client_name
    assert "393338880001" not in stored.phone


def test_reschedule_and_cancel_sync_calendar(db, plantare, monkeypatch):
    _enable_calendar(monkeypatch)
    appointment = create_appointment(
        db,
        phone="393338880002",
        client_name="Paolo Gialli",
        service_id=plantare.id,
        start_at=datetime(2026, 12, 24, 9, 0, tzinfo=ROME),
        now=FROZEN_NOW,
    )
    event_id = appointment.google_event_id
    reschedule_appointment(
        db,
        appointment.id,
        datetime(2026, 12, 24, 11, 0, tzinfo=ROME),
        phone="393338880002",
        now=FROZEN_NOW,
    )
    event = memory_calendar().events[event_id]
    assert event["start"].astimezone(ROME).hour == 11
    cancel_appointment(db, appointment.id, phone="393338880002")
    assert memory_calendar().events[event_id]["status"] == "cancelled"


def test_calendar_failure_does_not_confirm_booking(db, plantare, monkeypatch):
    _enable_calendar(monkeypatch)
    memory_calendar().fail_next = True
    try:
        create_appointment(
            db,
            phone="393338880003",
            client_name="Sara",
            service_id=plantare.id,
            start_at=datetime(2026, 12, 24, 9, 0, tzinfo=ROME),
            now=FROZEN_NOW,
        )
        raised = False
    except BookingError:
        raised = True
    assert raised
    assert db.query(Appointment).count() == 0
