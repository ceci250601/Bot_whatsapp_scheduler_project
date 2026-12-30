from datetime import datetime, timedelta

from app.config import get_settings
from app.models import Appointment, ReminderLog
from app.reminder_scheduler import _send_now, reset_reminder_scheduler, scheduled_jobs
from app.schema_migrate import ensure_schema
from tests.conftest import FROZEN_NOW, ROME, make_appointment


def _enable_reminders(monkeypatch) -> None:
    monkeypatch.setenv("REMINDERS_ENABLED", "true")
    monkeypatch.setenv("REMINDER_HOURS_BEFORE", "20")
    get_settings.cache_clear()
    reset_reminder_scheduler()


def _create(client, service_id: int, start: datetime, phone: str) -> dict:
    created = client.post(
        "/api/appointments",
        json={
            "phone": phone,
            "client_name": "Log Test",
            "service_id": service_id,
            "start_at": start.isoformat(),
        },
    )
    assert created.status_code == 200, created.text
    return created.json()


def test_forced_send_works_outside_window_and_keeps_automatic_job(client, db, plantare, monkeypatch):
    _enable_reminders(monkeypatch)
    created = _create(client, plantare.id, datetime(2026, 12, 26, 11, 0, tzinfo=ROME), "3335550601")
    appointment_id = created["id"]
    assert appointment_id in scheduled_jobs()
    assert created["reminder_sent_at"] is None

    sent = client.post(f"/api/appointments/{appointment_id}/reminder")
    assert sent.status_code == 200, sent.text
    body = sent.json()
    assert body["log"]["trigger"] == "manuale_singolo"
    assert body["log"]["channel"] == "demo"
    assert body["log"]["outcome"] == "inviato"
    assert "inviato" in body["message"].lower()
    stored = db.get(Appointment, appointment_id)
    assert stored is not None
    assert stored.reminder_sent_at is None
    assert appointment_id in scheduled_jobs()
    logs = client.get(f"/api/appointments/{appointment_id}/reminders").json()
    assert len(logs) == 1
    assert "333" not in str(logs)
    assert "Log Test" not in str(logs)


def test_forced_send_works_after_reminder_already_sent(client, db, plantare, monkeypatch):
    _enable_reminders(monkeypatch)
    created = _create(client, plantare.id, datetime(2026, 12, 23, 18, 0, tzinfo=ROME), "3335550602")
    appointment_id = created["id"]
    stored = db.get(Appointment, appointment_id)
    assert stored is not None
    assert stored.reminder_sent_at is not None

    again = client.post(f"/api/appointments/{appointment_id}/reminder")
    assert again.status_code == 200, again.text
    logs = client.get(f"/api/appointments/{appointment_id}/reminders").json()
    assert [item["trigger"] for item in logs] == ["automatico", "manuale_singolo"]
    assert all(item["outcome"] == "inviato" for item in logs)


def test_forced_send_refuses_past_and_missing_appointments(client, db, plantare):
    past = make_appointment(db, plantare, datetime(2026, 12, 22, 11, 0, tzinfo=ROME), phone="393335550603")
    refused = client.post(f"/api/appointments/{past.id}/reminder")
    assert refused.status_code == 400
    assert "già passato" in refused.json()["detail"]

    missing = client.post("/api/appointments/99999/reminder")
    assert missing.status_code == 404
    assert "non trovato" in missing.json()["detail"].lower()


def test_global_manual_run_logs_manuale_globale(client, db, plantare):
    appointment = make_appointment(db, plantare, datetime(2026, 12, 23, 18, 0, tzinfo=ROME), phone="393335550604")
    run = client.post("/api/reminders/run")
    assert run.status_code == 200
    logs = client.get(f"/api/appointments/{appointment.id}/reminders").json()
    assert len(logs) == 1
    assert logs[0]["trigger"] == "manuale_globale"
    assert logs[0]["outcome"] == "inviato"
    assert logs[0]["channel"] == "demo"


def test_failed_and_retry_attempts_are_logged(client, db, plantare, monkeypatch):
    _enable_reminders(monkeypatch)
    monkeypatch.setattr("app.reminders._deliver", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("Twilio 21654: ContentSid Required")))
    created = _create(client, plantare.id, datetime(2026, 12, 23, 18, 0, tzinfo=ROME), "3335550605")
    appointment_id = created["id"]
    logs = client.get(f"/api/appointments/{appointment_id}/reminders").json()
    assert logs[0]["trigger"] == "automatico"
    assert logs[0]["outcome"] == "fallito"
    assert "21654" in logs[0]["error_detail"]
    assert "333" not in logs[0]["error_detail"]

    stored = db.get(Appointment, appointment_id)
    assert stored is not None
    _send_now(db, stored, now=FROZEN_NOW, retry=True)
    logs = client.get(f"/api/appointments/{appointment_id}/reminders").json()
    assert [item["trigger"] for item in logs] == ["automatico", "retry"]
    assert all(item["outcome"] == "fallito" for item in logs)


def test_delete_appointment_removes_reminder_logs(client, db, plantare, monkeypatch):
    _enable_reminders(monkeypatch)
    created = _create(client, plantare.id, datetime(2026, 12, 26, 12, 0, tzinfo=ROME), "3335550606")
    appointment_id = created["id"]
    sent = client.post(f"/api/appointments/{appointment_id}/reminder")
    assert sent.status_code == 200
    assert db.query(ReminderLog).filter(ReminderLog.appointment_id == appointment_id).count() == 1
    deleted = client.delete(f"/api/appointments/{appointment_id}")
    assert deleted.status_code == 204
    assert db.query(ReminderLog).filter(ReminderLog.appointment_id == appointment_id).count() == 0


def test_ensure_schema_creates_reminder_logs_table(db):
    from app import database

    with database.engine.begin() as connection:
        connection.exec_driver_sql("DROP TABLE IF EXISTS reminder_logs")
    ensure_schema(database.engine)
    ensure_schema(database.engine)
    from app.models import Service

    created = make_appointment(db, db.query(Service).first(), datetime(2026, 12, 26, 10, 0, tzinfo=ROME))
    db.add(
        ReminderLog(
            appointment_id=created.id,
            trigger="manuale_singolo",
            channel="demo",
            outcome="inviato",
        )
    )
    db.commit()
    assert db.query(ReminderLog).count() == 1
