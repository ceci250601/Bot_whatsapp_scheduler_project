from datetime import datetime, timedelta

from app.calendar.factory import memory_calendar, reset_calendar_client
from app.config import get_settings
from app.models import Appointment, Message
from app.reminder_scheduler import reminder_trigger_at, reset_reminder_scheduler, scheduled_jobs
from app.scheduling.booking import create_appointment
from tests.conftest import FROZEN_NOW, ROME


def _enable_reminders(monkeypatch) -> None:
    monkeypatch.setenv("REMINDERS_ENABLED", "true")
    monkeypatch.setenv("REMINDER_HOURS_BEFORE", "20")
    get_settings.cache_clear()
    reset_reminder_scheduler()


def _enable_calendar(monkeypatch) -> None:
    monkeypatch.setenv("GOOGLE_CALENDAR_ENABLED", "true")
    monkeypatch.setenv("GOOGLE_CALENDAR_ADAPTER", "memory")
    monkeypatch.setenv("PRIVACY_MINIMAL_DB", "true")
    monkeypatch.setenv("PRIVACY_HASH_PEPPER", "test-pepper")
    get_settings.cache_clear()
    reset_calendar_client()


def _create(client, service_id: int, start: datetime, phone: str = "3335550401", name: str = "Elena Neri") -> dict:
    created = client.post(
        "/api/appointments",
        json={
            "phone": phone,
            "client_name": name,
            "service_id": service_id,
            "start_at": start.isoformat(),
            "notes": "Nota iniziale",
        },
    )
    assert created.status_code == 200, created.text
    return created.json()


def test_patch_updates_contact_details_without_whatsapp(client, db, plantare):
    start = datetime(2026, 12, 24, 10, 17, tzinfo=ROME)
    created = _create(client, plantare.id, start)
    patched = client.patch(
        f"/api/appointments/{created['id']}",
        json={
            "client_name": "Elena Neri Aggiornata",
            "phone": "3335550499",
            "notes": "Preferisce il mattino",
        },
    )
    assert patched.status_code == 200, patched.text
    body = patched.json()
    assert body["client_name"] == "Elena Neri Aggiornata"
    assert body["phone"] == "393335550499"
    assert body["notes"] == "Preferisce il mattino"
    assert body["start_at"].startswith("2026-12-24T10:17:00")
    stored = db.get(Appointment, created["id"])
    assert stored is not None
    assert stored.client_name == "Elena Neri Aggiornata"
    assert db.query(Message).count() == 0


def test_patch_reschedule_rejects_overlap_and_excludes_itself(client, plantare):
    first = _create(client, plantare.id, datetime(2026, 12, 24, 11, 0, tzinfo=ROME), phone="3335550402")
    second = _create(
        client,
        plantare.id,
        datetime(2026, 12, 24, 15, 0, tzinfo=ROME),
        phone="3335550403",
        name="Marco Blu",
    )

    same_time = client.patch(
        f"/api/appointments/{first['id']}",
        json={"start_at": datetime(2026, 12, 24, 11, 0, tzinfo=ROME).isoformat()},
    )
    assert same_time.status_code == 200, same_time.text

    overlapping = client.patch(
        f"/api/appointments/{second['id']}",
        json={"start_at": datetime(2026, 12, 24, 11, 20, tzinfo=ROME).isoformat()},
    )
    assert overlapping.status_code == 409
    assert "Occupato" in overlapping.json()["detail"]

    availability = client.get(
        "/api/availability",
        params={
            "service_id": plantare.id,
            "day": "2026-12-24",
            "start_at": datetime(2026, 12, 24, 11, 0, tzinfo=ROME).isoformat(),
            "exclude_appointment_id": first["id"],
        },
    )
    assert availability.status_code == 200
    check = availability.json()["check"]
    assert check["available"] is True
    occupied_ids = [item["appointment_id"] for item in availability.json()["occupied"]]
    assert first["id"] not in occupied_ids
    assert second["id"] in occupied_ids


def test_patch_reschedule_replaces_reminder_job(client, db, plantare, monkeypatch):
    _enable_reminders(monkeypatch)
    created = _create(client, plantare.id, datetime(2026, 12, 24, 11, 0, tzinfo=ROME), phone="3335550404")
    appointment_id = created["id"]
    assert scheduled_jobs()[appointment_id] == datetime(2026, 12, 23, 15, 0, tzinfo=ROME)

    patched = client.patch(
        f"/api/appointments/{appointment_id}",
        json={"start_at": datetime(2026, 12, 24, 16, 0, tzinfo=ROME).isoformat()},
    )
    assert patched.status_code == 200, patched.text
    jobs = scheduled_jobs()
    assert jobs[appointment_id] == datetime(2026, 12, 23, 20, 0, tzinfo=ROME)
    stored = db.get(Appointment, appointment_id)
    assert stored is not None
    assert stored.reminder_sent_at is None
    assert reminder_trigger_at(stored.start_at) == jobs[appointment_id]
    assert db.query(Message).count() == 0


def test_patch_service_change_updates_duration_and_calendar(client, db, plantare, facciale, monkeypatch):
    _enable_calendar(monkeypatch)
    appointment = create_appointment(
        db,
        phone="393335550405",
        client_name="Laura Calendar",
        service_id=plantare.id,
        start_at=datetime(2026, 12, 24, 9, 0, tzinfo=ROME),
        now=FROZEN_NOW,
        staff=True,
    )
    event_id = appointment.google_event_id
    patched = client.patch(
        f"/api/appointments/{appointment.id}",
        json={
            "service_id": facciale.id,
            "client_name": "Laura Calendar",
            "start_at": datetime(2026, 12, 24, 9, 0, tzinfo=ROME).isoformat(),
        },
    )
    assert patched.status_code == 200, patched.text
    body = patched.json()
    assert body["service_id"] == facciale.id
    end = datetime.fromisoformat(body["end_at"])
    start = datetime.fromisoformat(body["start_at"])
    assert end - start == timedelta(minutes=facciale.duration_minutes)
    event = memory_calendar().events[event_id]
    assert event["end"].astimezone(ROME) == datetime(2026, 12, 24, 9, 0, tzinfo=ROME) + timedelta(
        minutes=facciale.duration_minutes
    )
    assert "Facciale" in event["summary"] or facciale.name in event["summary"]


def test_patch_privacy_updates_calendar_without_persisting_pii(client, db, plantare, monkeypatch):
    _enable_calendar(monkeypatch)
    appointment = create_appointment(
        db,
        phone="393335550406",
        client_name="Giulia Privacy",
        service_id=plantare.id,
        start_at=datetime(2026, 12, 24, 10, 0, tzinfo=ROME),
        now=FROZEN_NOW,
        staff=True,
    )
    patched = client.patch(
        f"/api/appointments/{appointment.id}",
        json={"client_name": "Giulia Nuova", "phone": "3335550407"},
    )
    assert patched.status_code == 200, patched.text
    stored = db.get(Appointment, appointment.id)
    assert stored is not None
    assert stored.client_name.startswith("Cliente #")
    assert "Giulia" not in stored.client_name
    assert "333" not in stored.phone
    event = memory_calendar().events[appointment.google_event_id]
    assert "Giulia Nuova" in event["summary"]
    assert "393335550407" in event["description"]
    assert db.query(Message).count() == 0


def test_patch_privacy_without_calendar_explains_limitation(client, plantare, monkeypatch):
    monkeypatch.setenv("PRIVACY_MINIMAL_DB", "true")
    monkeypatch.setenv("PRIVACY_HASH_PEPPER", "test-pepper")
    get_settings.cache_clear()
    created = _create(client, plantare.id, datetime(2026, 12, 24, 12, 0, tzinfo=ROME), phone="3335550408")
    patched = client.patch(
        f"/api/appointments/{created['id']}",
        json={"client_name": "Nome Nuovo"},
    )
    assert patched.status_code == 400
    assert "privacy" in patched.json()["detail"].lower()


def test_delete_removes_row_reminder_job_and_calendar_event(client, db, plantare, monkeypatch):
    _enable_reminders(monkeypatch)
    _enable_calendar(monkeypatch)
    appointment = create_appointment(
        db,
        phone="393335550409",
        client_name="Da Eliminare",
        service_id=plantare.id,
        start_at=datetime(2026, 12, 24, 11, 0, tzinfo=ROME),
        now=FROZEN_NOW,
        staff=True,
    )
    event_id = appointment.google_event_id
    assert appointment.id in scheduled_jobs()
    deleted = client.delete(f"/api/appointments/{appointment.id}")
    assert deleted.status_code == 204
    assert db.get(Appointment, appointment.id) is None
    assert appointment.id not in scheduled_jobs()
    assert memory_calendar().events[event_id]["status"] == "cancelled"
    listed = client.get("/api/appointments", params={"status": "confirmed"}).json()
    assert all(item["id"] != appointment.id for item in listed)
    assert db.query(Message).count() == 0


def test_cancel_endpoint_still_soft_cancels(client, db, plantare):
    created = _create(client, plantare.id, datetime(2026, 12, 24, 14, 30, tzinfo=ROME), phone="3335550410")
    cancelled = client.post(f"/api/appointments/{created['id']}/cancel")
    assert cancelled.status_code == 200
    stored = db.get(Appointment, created["id"])
    assert stored is not None
    assert stored.status == "cancelled"
