from datetime import datetime, timedelta

from app.config import get_settings
from app.reminder_scheduler import reset_reminder_scheduler
from app.timeutils import ensure_aware
from tests.conftest import FROZEN_NOW, ROME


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
            "client_name": "Banner Test",
            "service_id": service_id,
            "start_at": start.isoformat(),
        },
    )
    assert created.status_code == 200, created.text
    return created.json()


def test_create_api_reports_scheduled_reminder(client, plantare, monkeypatch):
    _enable_reminders(monkeypatch)
    body = _create(client, plantare.id, datetime(2026, 12, 24, 15, 0, tzinfo=ROME), "3335550501")
    assert body["reminder_status"] == "scheduled"
    scheduled = ensure_aware(datetime.fromisoformat(body["reminder_scheduled_at"]))
    assert scheduled == datetime(2026, 12, 23, 19, 0, tzinfo=ROME)
    assert body["reminder_retry_at"] is None
    assert body["reminder_sent_at"] is None


def test_create_api_reports_reminder_sent_immediately(client, plantare, monkeypatch):
    _enable_reminders(monkeypatch)
    body = _create(client, plantare.id, datetime(2026, 12, 23, 18, 0, tzinfo=ROME), "3335550502")
    assert body["reminder_status"] == "sent"
    assert body["reminder_sent_at"]
    assert body["reminder_retry_at"] is None


def test_create_api_reports_failed_reminder_with_retry(client, plantare, monkeypatch):
    _enable_reminders(monkeypatch)
    monkeypatch.setattr("app.reminders.send_one_reminder", lambda *args, **kwargs: "failed")
    body = _create(client, plantare.id, datetime(2026, 12, 23, 18, 0, tzinfo=ROME), "3335550503")
    assert body["reminder_status"] == "failed"
    retry = ensure_aware(datetime.fromisoformat(body["reminder_retry_at"]))
    assert retry == FROZEN_NOW + timedelta(minutes=3)
    assert body["reminder_sent_at"] is None


def test_create_api_reports_failed_reminder_without_retry(client, plantare, monkeypatch):
    _enable_reminders(monkeypatch)
    monkeypatch.setattr("app.reminders.send_one_reminder", lambda *args, **kwargs: "skipped")
    body = _create(client, plantare.id, datetime(2026, 12, 23, 18, 0, tzinfo=ROME), "3335550504")
    assert body["reminder_status"] == "failed"
    assert body["reminder_retry_at"] is None
    assert body["reminder_sent_at"] is None


def test_create_api_reports_disabled_reminders(client, plantare):
    body = _create(client, plantare.id, datetime(2026, 12, 24, 15, 0, tzinfo=ROME), "3335550505")
    assert body["reminder_status"] == "disabled"
    assert body["reminder_scheduled_at"] is None
    assert body["reminder_retry_at"] is None


def test_patch_api_reports_rescheduled_reminder(client, plantare, monkeypatch):
    _enable_reminders(monkeypatch)
    created = _create(client, plantare.id, datetime(2026, 12, 24, 11, 0, tzinfo=ROME), "3335550506")
    patched = client.patch(
        f"/api/appointments/{created['id']}",
        json={"start_at": datetime(2026, 12, 24, 16, 0, tzinfo=ROME).isoformat()},
    )
    assert patched.status_code == 200, patched.text
    body = patched.json()
    assert body["reminder_status"] == "scheduled"
    scheduled = ensure_aware(datetime.fromisoformat(body["reminder_scheduled_at"]))
    assert scheduled == datetime(2026, 12, 23, 20, 0, tzinfo=ROME)
