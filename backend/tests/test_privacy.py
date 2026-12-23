from datetime import datetime

from app.config import get_settings
from app.models import Appointment, Conversation, Message
from app.privacy import hash_phone
from app.scheduling.booking import cancel_appointment, create_appointment, reschedule_appointment
from tests.conftest import FROZEN_NOW, ROME

PHONE = "393337770001"
NAME = "Francesca Neri"


def _enable_privacy(monkeypatch):
    monkeypatch.setenv("PRIVACY_MINIMAL_DB", "true")
    monkeypatch.setenv("PRIVACY_HASH_PEPPER", "test-pepper")
    get_settings.cache_clear()


def _db_dump(db) -> str:
    chunks = []
    for row in db.query(Appointment).all():
        chunks.append(f"{row.phone}|{row.phone_hash}|{row.client_name}|{row.display_code}|{row.notes}")
    for row in db.query(Conversation).all():
        chunks.append(f"{row.phone}|{row.phone_hash}|{row.client_name}|{row.profile_name}|{row.display_code}|{row.state_payload}")
    for row in db.query(Message).all():
        chunks.append(f"{row.phone}|{row.body}|{row.payload}")
    return "\n".join(chunks)


def test_privacy_booking_flow_hides_pii(client, db, plantare, monkeypatch):
    _enable_privacy(monkeypatch)
    client.post("/api/demo/inbound", json={"phone": PHONE, "text": "ciao", "profile_name": NAME})
    client.post("/api/demo/inbound", json={"phone": PHONE, "interactive_id": "menu_book"})
    client.post("/api/demo/inbound", json={"phone": PHONE, "interactive_id": f"service_{plantare.id}"})
    client.post("/api/demo/inbound", json={"phone": PHONE, "interactive_id": "day_2026-12-24"})
    client.post("/api/demo/inbound", json={"phone": PHONE, "interactive_id": "time_10:00"})
    client.post("/api/demo/inbound", json={"phone": PHONE, "text": NAME})
    confirm = client.post("/api/demo/inbound", json={"phone": PHONE, "interactive_id": "confirm_yes"})
    assert confirm.status_code == 200

    dump = _db_dump(db)
    assert PHONE not in dump
    assert NAME not in dump
    appointment = db.query(Appointment).one()
    assert appointment.phone == hash_phone(PHONE)
    assert appointment.phone_hash == hash_phone(PHONE)
    assert appointment.client_name.startswith("Cliente #")
    assert appointment.display_code.startswith("Cliente #")

    listed = client.get("/api/appointments", params={"phone": PHONE}).json()
    assert len(listed) == 1
    assert listed[0]["client_name"].startswith("Cliente #")
    assert PHONE not in listed[0]["phone"]

    moved = reschedule_appointment(
        db,
        appointment.id,
        datetime(2026, 12, 24, 11, 0, tzinfo=ROME),
        phone=PHONE,
        now=FROZEN_NOW,
    )
    assert moved.start_at.astimezone(ROME).hour == 11
    cancel_appointment(db, appointment.id, phone=PHONE)
    db.refresh(appointment)
    assert appointment.status == "cancelled"
    assert PHONE not in _db_dump(db)
    assert NAME not in _db_dump(db)


def test_privacy_demo_dashboard_uses_anonymous_code(client, monkeypatch):
    _enable_privacy(monkeypatch)
    client.post("/api/demo/inbound", json={"phone": PHONE, "text": "ciao", "profile_name": NAME})
    conversations = client.get("/api/conversations").json()
    assert conversations
    assert conversations[0]["client_name"].startswith("Cliente #")
    assert PHONE not in conversations[0]["phone"]
    session = client.get(f"/api/demo/session/{PHONE}").json()
    assert session["display_code"].startswith("Cliente #")
    assert session["privacy_minimal_db"] is True
    history = client.get(f"/api/conversations/{PHONE}/messages").json()
    menu = next(item for item in history if item["direction"] == "outbound")
    assert menu["payload"].get("sections")
    assert any(row["id"] == "menu_book" for section in menu["payload"]["sections"] for row in section["rows"])
