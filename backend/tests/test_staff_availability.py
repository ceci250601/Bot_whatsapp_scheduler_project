from datetime import datetime, timedelta

from app.calendar.factory import memory_calendar, reset_calendar_client
from app.config import get_settings
from app.models import Message
from app.privacy import display_code_for_hash, hash_phone
from app.scheduling.booking import BookingError, create_appointment
from app.timeutils import ensure_aware
from tests.conftest import FROZEN_NOW, ROME, make_appointment


def _enable_calendar(monkeypatch):
    monkeypatch.setenv("GOOGLE_CALENDAR_ENABLED", "true")
    monkeypatch.setenv("GOOGLE_CALENDAR_ADAPTER", "memory")
    monkeypatch.setenv("PRIVACY_MINIMAL_DB", "true")
    monkeypatch.setenv("PRIVACY_HASH_PEPPER", "test-pepper")
    get_settings.cache_clear()
    reset_calendar_client()


def test_dashboard_creates_appointment_at_arbitrary_minute(client, db):
    service_id = client.get("/api/services").json()[0]["id"]
    start = datetime(2026, 12, 23, 10, 37, tzinfo=ROME)
    created = client.post(
        "/api/appointments",
        json={
            "phone": "3335550201",
            "client_name": "Elena Neri",
            "service_id": service_id,
            "start_at": start.isoformat(),
        },
    )
    assert created.status_code == 200
    body = created.json()
    assert body["start_at"].startswith("2026-12-23T10:37:00")
    end = ensure_aware(datetime.fromisoformat(body["end_at"]))
    assert end == start + timedelta(minutes=body["duration_minutes"])
    assert db.query(Message).count() == 0


def test_dashboard_rejects_overlap_using_service_duration(client, plantare):
    first = client.post(
        "/api/appointments",
        json={
            "phone": "3335550202",
            "client_name": "Anna Verdi",
            "service_id": plantare.id,
            "start_at": datetime(2026, 12, 23, 11, 50, tzinfo=ROME).isoformat(),
        },
    )
    assert first.status_code == 200

    overlapping = client.post(
        "/api/appointments",
        json={
            "phone": "3335550203",
            "client_name": "Marco Blu",
            "service_id": plantare.id,
            "start_at": datetime(2026, 12, 23, 12, 37, tzinfo=ROME).isoformat(),
        },
    )
    assert overlapping.status_code == 409
    detail = overlapping.json()["detail"]
    assert "Occupato" in detail
    assert "11:50" in detail
    assert "12:40" in detail
    assert "Anna Verdi" in detail


def test_whatsapp_booking_still_requires_slot_grid(db, plantare):
    try:
        create_appointment(
            db,
            phone="393331110099",
            client_name="Cliente Bot",
            service_id=plantare.id,
            start_at=datetime(2026, 12, 23, 10, 37, tzinfo=ROME),
            now=FROZEN_NOW,
        )
        raised = False
    except BookingError as exc:
        raised = True
        assert "slot" in exc.message.lower() or "disponibile" in exc.message.lower()
    assert raised


def test_staff_create_allows_outside_working_hours(db, plantare):
    appointment = create_appointment(
        db,
        phone="393331110088",
        client_name="Fuori Orario",
        service_id=plantare.id,
        start_at=datetime(2026, 12, 23, 13, 10, tzinfo=ROME),
        now=FROZEN_NOW,
        staff=True,
    )
    assert ensure_aware(appointment.start_at) == datetime(2026, 12, 23, 13, 10, tzinfo=ROME)


def test_availability_endpoint_reports_free_and_conflict(client, plantare):
    day = "2026-12-23"
    booked = client.post(
        "/api/appointments",
        json={
            "phone": "3335550204",
            "client_name": "Laura Neri",
            "service_id": plantare.id,
            "start_at": datetime(2026, 12, 23, 11, 50, tzinfo=ROME).isoformat(),
        },
    )
    assert booked.status_code == 200

    overview = client.get("/api/availability", params={"service_id": plantare.id, "day": day})
    assert overview.status_code == 200
    body = overview.json()
    assert body["duration_minutes"] == plantare.duration_minutes
    assert any(item["kind"] == "appointment" and "11:50" in item["label"] for item in body["occupied"])
    assert any(item["fits_duration"] for item in body["free"])
    assert body["check"] is None

    free = client.get(
        "/api/availability",
        params={
            "service_id": plantare.id,
            "day": day,
            "start_at": datetime(2026, 12, 23, 9, 7, tzinfo=ROME).isoformat(),
        },
    )
    assert free.status_code == 200
    check = free.json()["check"]
    assert check["available"] is True
    assert check["message"] == "Libero: 09:07–09:57"

    busy = client.get(
        "/api/availability",
        params={
            "service_id": plantare.id,
            "day": day,
            "start_at": datetime(2026, 12, 23, 12, 37, tzinfo=ROME).isoformat(),
        },
    )
    assert busy.status_code == 200
    conflict = busy.json()["check"]
    assert conflict["available"] is False
    assert conflict["message"].startswith("Occupato:")
    assert "si sovrappone a Laura Neri 11:50–12:40" in conflict["message"]
    assert "Riflessologia plantare" in conflict["message"]


def test_availability_outside_hours_warns_but_marks_free(client, plantare):
    response = client.get(
        "/api/availability",
        params={
            "service_id": plantare.id,
            "day": "2026-12-23",
            "start_at": datetime(2026, 12, 23, 13, 10, tzinfo=ROME).isoformat(),
        },
    )
    assert response.status_code == 200
    check = response.json()["check"]
    assert check["available"] is True
    assert check["outside_hours"] is True
    assert check["warnings"]
    assert "fuori dagli orari" in check["warnings"][0]


def test_availability_privacy_uses_client_code(client, db, plantare, monkeypatch):
    monkeypatch.setenv("PRIVACY_MINIMAL_DB", "true")
    get_settings.cache_clear()
    phone = "393335550205"
    make_appointment(db, plantare, datetime(2026, 12, 23, 10, 0, tzinfo=ROME), phone=phone)
    response = client.get(
        "/api/availability",
        params={
            "service_id": plantare.id,
            "day": "2026-12-23",
            "start_at": datetime(2026, 12, 23, 10, 20, tzinfo=ROME).isoformat(),
        },
    )
    assert response.status_code == 200
    body = response.json()
    code = display_code_for_hash(hash_phone(phone))
    assert any(code in item["label"] for item in body["occupied"])
    assert "Maria Rossi" not in str(body)
    assert phone not in str(body)
    assert code in body["check"]["message"]


def test_staff_overlap_with_calendar_busy(client, plantare, monkeypatch):
    _enable_calendar(monkeypatch)
    memory_calendar().add_manual_block(
        datetime(2026, 12, 24, 10, 0, tzinfo=ROME),
        datetime(2026, 12, 24, 11, 0, tzinfo=ROME),
        summary="Impegno personale",
    )
    blocked = client.post(
        "/api/appointments",
        json={
            "phone": "3335550206",
            "client_name": "Calendario Occupato",
            "service_id": plantare.id,
            "start_at": datetime(2026, 12, 24, 10, 20, tzinfo=ROME).isoformat(),
        },
    )
    assert blocked.status_code == 409
    assert "calendario" in blocked.json()["detail"].lower()

    overview = client.get(
        "/api/availability",
        params={"service_id": plantare.id, "day": "2026-12-24"},
    )
    assert overview.status_code == 200
    labels = " ".join(item["label"] for item in overview.json()["occupied"])
    assert "Impegno sul calendario" in labels
    assert "Impegno personale" not in labels
