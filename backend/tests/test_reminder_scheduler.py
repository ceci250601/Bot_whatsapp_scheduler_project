from datetime import datetime, timedelta

from app.config import get_settings
from app.models import Appointment, Message
from app.reminder_scheduler import (
    rebuild_reminder_jobs,
    reminder_trigger_at,
    reset_reminder_scheduler,
    scheduled_jobs,
    start_reminder_scheduler,
    stop_reminder_scheduler,
)
from app.scheduling.booking import cancel_appointment, create_appointment, reschedule_appointment
from app.timeutils import ensure_aware
from tests.conftest import FROZEN_NOW, ROME, make_appointment


def _enable_reminders(monkeypatch) -> None:
    monkeypatch.setenv("REMINDERS_ENABLED", "true")
    monkeypatch.setenv("REMINDER_HOURS_BEFORE", "20")
    get_settings.cache_clear()
    reset_reminder_scheduler()


def test_create_schedules_reminder_at_start_minus_hours(db, plantare, monkeypatch):
    _enable_reminders(monkeypatch)
    start = datetime(2026, 12, 24, 11, 0, tzinfo=ROME)
    appointment = create_appointment(
        db,
        phone="393331110201",
        client_name="Laura Timer",
        service_id=plantare.id,
        start_at=start,
        now=FROZEN_NOW,
    )
    jobs = scheduled_jobs()
    assert appointment.id in jobs
    assert jobs[appointment.id] == reminder_trigger_at(start)
    assert jobs[appointment.id] == datetime(2026, 12, 23, 15, 0, tzinfo=ROME)
    assert appointment.reminder_sent_at is None


def test_reschedule_replaces_reminder_job(db, plantare, monkeypatch):
    _enable_reminders(monkeypatch)
    appointment = create_appointment(
        db,
        phone="393331110202",
        client_name="Sposta Timer",
        service_id=plantare.id,
        start_at=datetime(2026, 12, 24, 11, 0, tzinfo=ROME),
        now=FROZEN_NOW,
    )
    updated = reschedule_appointment(
        db,
        appointment.id,
        datetime(2026, 12, 24, 16, 0, tzinfo=ROME),
        phone="393331110202",
        now=FROZEN_NOW,
    )
    jobs = scheduled_jobs()
    assert jobs[updated.id] == datetime(2026, 12, 23, 20, 0, tzinfo=ROME)
    assert updated.reminder_sent_at is None


def test_cancel_removes_reminder_job(db, plantare, monkeypatch):
    _enable_reminders(monkeypatch)
    appointment = create_appointment(
        db,
        phone="393331110203",
        client_name="Annulla Timer",
        service_id=plantare.id,
        start_at=datetime(2026, 12, 24, 11, 0, tzinfo=ROME),
        now=FROZEN_NOW,
    )
    assert appointment.id in scheduled_jobs()
    cancel_appointment(db, appointment.id, phone="393331110203")
    assert appointment.id not in scheduled_jobs()


def test_due_reminder_is_sent_immediately_on_create(db, plantare, monkeypatch):
    _enable_reminders(monkeypatch)
    appointment = create_appointment(
        db,
        phone="393331110204",
        client_name="Subito Timer",
        service_id=plantare.id,
        start_at=datetime(2026, 12, 23, 18, 0, tzinfo=ROME),
        now=FROZEN_NOW,
    )
    db.refresh(appointment)
    assert appointment.reminder_sent_at is not None
    assert appointment.id not in scheduled_jobs()
    assert db.query(Message).filter(Message.phone == appointment.phone).count() == 1


def test_rebuild_on_startup_schedules_future_and_sends_due(db, plantare, monkeypatch):
    _enable_reminders(monkeypatch)
    future = make_appointment(db, plantare, datetime(2026, 12, 24, 11, 0, tzinfo=ROME), phone="393331110205")
    due = make_appointment(db, plantare, datetime(2026, 12, 23, 18, 0, tzinfo=ROME), phone="393331110206")
    scheduled = rebuild_reminder_jobs(db, now=FROZEN_NOW)
    db.refresh(future)
    db.refresh(due)
    jobs = scheduled_jobs()
    assert scheduled == 1
    assert jobs[future.id] == datetime(2026, 12, 23, 15, 0, tzinfo=ROME)
    assert future.reminder_sent_at is None
    assert due.reminder_sent_at is not None
    assert due.id not in jobs


def test_startup_logs_and_manual_run_still_works(client, db, plantare, monkeypatch):
    _enable_reminders(monkeypatch)
    start_reminder_scheduler()
    try:
        created = client.post(
            "/api/appointments",
            json={
                "phone": "3335550301",
                "client_name": "Api Timer",
                "service_id": plantare.id,
                "start_at": datetime(2026, 12, 24, 11, 0, tzinfo=ROME).isoformat(),
            },
        )
        assert created.status_code == 200
        body = created.json()
        assert body["reminder_status"] == "scheduled"
        trigger = ensure_aware(datetime.fromisoformat(body["reminder_trigger_at"]))
        assert trigger == datetime(2026, 12, 23, 15, 0, tzinfo=ROME)
        stored = db.get(Appointment, body["id"])
        assert stored is not None
        assert stored.id in scheduled_jobs()

        due = make_appointment(db, plantare, datetime(2026, 12, 23, 12, 0, tzinfo=ROME), phone="393331110207")
        run = client.post("/api/reminders/run")
        assert run.status_code == 200
        assert run.json()["sent"] >= 1
        db.refresh(due)
        assert due.reminder_sent_at is not None
    finally:
        stop_reminder_scheduler()


def test_disabled_reminders_do_not_schedule(db, plantare):
    appointment = create_appointment(
        db,
        phone="393331110208",
        client_name="Spento Timer",
        service_id=plantare.id,
        start_at=datetime(2026, 12, 24, 11, 0, tzinfo=ROME),
        now=FROZEN_NOW,
    )
    assert scheduled_jobs() == {}
    assert appointment.reminder_sent_at is None
