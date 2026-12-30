from datetime import datetime

from app.config import get_settings
from app.demo_contacts import purge_seeded_demo_contacts, resolve_demo_contact
from app.models import Appointment, Conversation, Message
from app.phones import normalize_phone
from tests.conftest import ROME, make_appointment


def test_normalize_demo_phone_accepts_common_italian_formats():
    assert normalize_phone("+39 333 123 4567") == "393331234567"
    assert normalize_phone("333 123 4567") == "393331234567"
    assert normalize_phone("0039 333 1234567") == "393331234567"
    assert normalize_phone("393331234567") == "393331234567"


def test_settings_expose_demo_contact_from_env(client, monkeypatch):
    monkeypatch.setenv("DEMO_CONTACT_NAME", "Contatto Demo")
    monkeypatch.setenv("DEMO_CONTACT_PHONE", "+39 333 123 4567")
    get_settings.cache_clear()
    body = client.get("/api/settings").json()
    assert body["demo_contact_name"] == "Contatto Demo"
    assert body["demo_contact_phone"] == "393331234567"


def test_demo_contact_uses_env_name_for_matching_number(client, monkeypatch):
    monkeypatch.setenv("DEMO_CONTACT_NAME", "Contatto Demo")
    monkeypatch.setenv("DEMO_CONTACT_PHONE", "3331234567")
    get_settings.cache_clear()
    body = client.get("/api/demo/contact", params={"phone": "+39 333 123 4567"}).json()
    assert body["phone"] == "393331234567"
    assert body["name"] == "Contatto Demo"
    assert body["label"] == "Contatto Demo · 393331234567"


def test_demo_contact_uses_saved_client_name_when_privacy_off(client, db):
    db.add(
        Conversation(
            phone="393339990001",
            client_name="Laura Neri",
            profile_name="Laura",
        )
    )
    db.commit()
    body = client.get("/api/demo/contact", params={"phone": "3339990001"}).json()
    assert body["name"] == "Laura Neri"
    assert body["label"] == "Laura Neri · 393339990001"


def test_demo_contact_hides_saved_name_when_privacy_on(client, db, monkeypatch):
    monkeypatch.setenv("PRIVACY_MINIMAL_DB", "true")
    get_settings.cache_clear()
    db.add(Conversation(phone="393339990002", client_name="Nome Segreto", profile_name="Nome Segreto"))
    db.commit()
    body = client.get("/api/demo/contact", params={"phone": "3339990002"}).json()
    assert body["name"] == ""
    assert body["label"] == "393339990002"
    assert "Nome Segreto" not in str(body)


def test_demo_contact_falls_back_to_number(client):
    body = client.get("/api/demo/contact", params={"phone": "3339990003"}).json()
    assert body == {"phone": "393339990003", "name": "", "label": "393339990003"}


def test_purge_removes_only_seeded_demo_contacts(db, plantare):
    db.add(Conversation(phone="393331110001", client_name="Maria Rossi", profile_name="Maria Rossi"))
    db.add(
        Message(
            phone="393331110001",
            direction="inbound",
            sender="client",
            body="ciao",
        )
    )
    make_appointment(db, plantare, datetime(2026, 12, 24, 10, 0, tzinfo=ROME), phone="393331110001")
    db.add(Conversation(phone="393339990099", client_name="Cliente Vera", profile_name="Cliente Vera"))
    real = make_appointment(db, plantare, datetime(2026, 12, 24, 11, 0, tzinfo=ROME), phone="393339990099")
    db.commit()

    removed = purge_seeded_demo_contacts(db)
    assert removed >= 1
    assert db.get(Conversation, "393331110001") is None
    assert db.query(Message).filter(Message.phone == "393331110001").count() == 0
    assert db.query(Appointment).filter(Appointment.phone == "393331110001").count() == 0
    assert db.get(Conversation, "393339990099") is not None
    assert db.get(Appointment, real.id) is not None


def test_resolve_demo_contact_without_db_name(db):
    assert resolve_demo_contact(db, "3339990004")["label"] == "393339990004"
