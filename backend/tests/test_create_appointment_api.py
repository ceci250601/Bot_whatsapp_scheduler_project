from datetime import timedelta

from app.config import get_settings
from app.models import Appointment, Message
from app.phones import normalize_italian_mobile
from app.privacy import display_code_for_hash, hash_phone
from app.timeutils import now_local


def _first_available_slot(client, service_id: int) -> dict:
    start = now_local().date()
    for offset in range(0, 15):
        day = start + timedelta(days=offset)
        response = client.get("/api/slots", params={"service_id": service_id, "day": day.isoformat()})
        assert response.status_code == 200
        slots = response.json()
        if slots:
            return slots[0]
    raise AssertionError("Nessuno slot libero nei prossimi giorni")


def test_normalize_italian_mobile_accepts_local_and_prefix():
    assert normalize_italian_mobile("3331234567") == "393331234567"
    assert normalize_italian_mobile("+39 333 1234567") == "393331234567"
    assert normalize_italian_mobile("0039 333 123 4567") == "393331234567"
    assert normalize_italian_mobile("whatsapp:+393331234567") == "393331234567"


def test_create_appointment_from_dashboard_payload(client, db):
    service_id = client.get("/api/services").json()[0]["id"]
    slot = _first_available_slot(client, service_id)
    created = client.post(
        "/api/appointments",
        json={
            "phone": "+39 333 555 0101",
            "client_name": "Laura Neri",
            "service_id": service_id,
            "start_at": slot["start_at"],
            "notes": "Prenotato al telefono",
        },
    )
    assert created.status_code == 200
    body = created.json()
    assert body["status"] == "confirmed"
    assert body["client_name"] == "Laura Neri"
    assert body["phone"] == "393335550101"
    assert body["notes"] == "Prenotato al telefono"
    assert body["start_at"] == slot["start_at"]

    listed = client.get("/api/appointments", params={"status": "confirmed"}).json()
    assert any(item["id"] == body["id"] for item in listed)

    remaining = client.get(
        "/api/slots",
        params={"service_id": service_id, "day": slot["start_at"][:10]},
    ).json()
    assert all(item["start_at"] != slot["start_at"] for item in remaining)

    assert db.query(Message).count() == 0


def test_create_appointment_without_country_prefix(client):
    service_id = client.get("/api/services").json()[0]["id"]
    slot = _first_available_slot(client, service_id)
    created = client.post(
        "/api/appointments",
        json={
            "phone": "3335550102",
            "client_name": "Paolo Blu",
            "service_id": service_id,
            "start_at": slot["start_at"],
        },
    )
    assert created.status_code == 200
    assert created.json()["phone"] == "393335550102"


def test_create_appointment_rejects_taken_slot_and_invalid_phone(client):
    service_id = client.get("/api/services").json()[0]["id"]
    slot = _first_available_slot(client, service_id)
    first = client.post(
        "/api/appointments",
        json={
            "phone": "3335550103",
            "client_name": "Anna Verdi",
            "service_id": service_id,
            "start_at": slot["start_at"],
        },
    )
    assert first.status_code == 200

    taken = client.post(
        "/api/appointments",
        json={
            "phone": "3335550104",
            "client_name": "Marco Neri",
            "service_id": service_id,
            "start_at": slot["start_at"],
        },
    )
    assert taken.status_code == 400
    assert "non è più disponibile" in taken.json()["detail"]

    invalid = client.post(
        "/api/appointments",
        json={
            "phone": "12345",
            "client_name": "Numero corto",
            "service_id": service_id,
            "start_at": slot["start_at"],
        },
    )
    assert invalid.status_code == 400
    assert "cellulare italiano" in invalid.json()["detail"]


def test_create_appointment_privacy_hides_name_and_phone(client, db, monkeypatch):
    monkeypatch.setenv("PRIVACY_MINIMAL_DB", "true")
    get_settings.cache_clear()

    service_id = client.get("/api/services").json()[0]["id"]
    slot = _first_available_slot(client, service_id)
    created = client.post(
        "/api/appointments",
        json={
            "phone": "+39 333 555 0105",
            "client_name": "Giulia Verdi",
            "service_id": service_id,
            "start_at": slot["start_at"],
            "notes": "Nota riservata",
        },
    )
    assert created.status_code == 200
    body = created.json()
    digest = hash_phone("393335550105")
    assert body["client_name"] == display_code_for_hash(digest)
    assert body["phone"] == display_code_for_hash(digest)
    assert body["notes"] == ""
    assert "333" not in body["phone"]
    assert "Giulia" not in body["client_name"]

    stored = db.get(Appointment, body["id"])
    assert stored is not None
    assert stored.phone == digest
    assert stored.client_name == display_code_for_hash(digest)
    assert stored.notes == ""
    assert db.query(Message).count() == 0
