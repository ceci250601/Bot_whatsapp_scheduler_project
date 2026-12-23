from datetime import datetime

from app.calendar.factory import memory_calendar, reset_calendar_client
from app.config import get_settings
from app.models import Appointment, Conversation
from app.privacy import hash_phone
from app.scheduling.booking import create_appointment
from tests.conftest import FROZEN_NOW, ROME

PHONE = "393336660001"
NAME = "Elena Neri"
PHONE_TWO = "393336660002"
NAME_TWO = "Marco Blu"


def _enable_privacy_and_calendar(monkeypatch):
    monkeypatch.setenv("PRIVACY_MINIMAL_DB", "true")
    monkeypatch.setenv("PRIVACY_HASH_PEPPER", "test-pepper")
    monkeypatch.setenv("GOOGLE_CALENDAR_ENABLED", "true")
    monkeypatch.setenv("GOOGLE_CALENDAR_ADAPTER", "memory")
    get_settings.cache_clear()
    reset_calendar_client()


def _book(db, plantare, phone: str, name: str, hour: int):
    return create_appointment(
        db,
        phone=phone,
        client_name=name,
        service_id=plantare.id,
        start_at=datetime(2026, 12, 24, hour, 0, tzinfo=ROME),
        now=FROZEN_NOW,
    )


def _assert_db_has_no_pii(db) -> None:
    dump = []
    for row in db.query(Appointment).all():
        dump.append(f"{row.phone}|{row.client_name}|{row.display_code}|{row.notes}")
        assert NAME not in (row.client_name or "")
        assert NAME_TWO not in (row.client_name or "")
        assert PHONE not in (row.phone or "")
        assert PHONE_TWO not in (row.phone or "")
        assert row.phone == hash_phone(row.phone)
    for row in db.query(Conversation).all():
        dump.append(f"{row.phone}|{row.client_name}|{row.profile_name}")
        assert NAME not in (row.client_name or "")
        assert NAME not in (row.profile_name or "")
        assert PHONE not in (row.phone or "")
    joined = "\n".join(dump)
    assert NAME not in joined
    assert PHONE not in joined


def test_dashboard_reads_live_names_from_calendar(client, db, plantare, monkeypatch):
    _enable_privacy_and_calendar(monkeypatch)
    appointment = _book(db, plantare, PHONE, NAME, 9)
    client.post("/api/demo/inbound", json={"phone": PHONE, "text": "ciao", "profile_name": NAME})

    listed = client.get("/api/appointments", params={"month": "2026-12"}).json()
    assert listed[0]["id"] == appointment.id
    assert listed[0]["client_name"] == NAME
    assert listed[0]["display_code"].startswith("Cliente #")
    assert PHONE not in listed[0]["phone"]

    agenda = client.get("/api/agenda", params={"month": "2026-12"}).json()
    assert agenda["appointments"][0]["client_name"] == NAME

    conversations = client.get("/api/conversations").json()
    match = next(item for item in conversations if item["display_code"] == appointment.display_code)
    assert match["client_name"] == NAME
    assert PHONE not in match["phone"]

    _assert_db_has_no_pii(db)


def test_monthly_agenda_uses_single_calendar_fetch(client, db, plantare, monkeypatch):
    _enable_privacy_and_calendar(monkeypatch)
    _book(db, plantare, PHONE, NAME, 9)
    _book(db, plantare, PHONE_TWO, NAME_TWO, 11)
    calendar = memory_calendar()
    calls = {"count": 0}
    original = calendar.list_events

    def wrapped(start, end):
        calls["count"] += 1
        return original(start, end)

    calendar.list_events = wrapped  # type: ignore[method-assign]
    response = client.get("/api/appointments", params={"month": "2026-12"})
    assert response.status_code == 200
    names = {item["client_name"] for item in response.json()}
    assert names == {NAME, NAME_TWO}
    assert calls["count"] == 1


def test_dashboard_falls_back_when_calendar_disabled(client, db, plantare, monkeypatch):
    _enable_privacy_and_calendar(monkeypatch)
    appointment = _book(db, plantare, PHONE, NAME, 9)
    client.post("/api/demo/inbound", json={"phone": PHONE, "text": "ciao", "profile_name": NAME})
    monkeypatch.setenv("GOOGLE_CALENDAR_ENABLED", "false")
    get_settings.cache_clear()

    listed = client.get("/api/appointments", params={"day": "2026-12-24"}).json()
    assert listed[0]["client_name"].startswith("Cliente #")
    assert listed[0]["client_name"] == appointment.display_code
    conversations = client.get("/api/conversations").json()
    assert conversations[0]["client_name"].startswith("Cliente #")
    _assert_db_has_no_pii(db)


def test_dashboard_falls_back_when_calendar_errors(client, db, plantare, monkeypatch):
    _enable_privacy_and_calendar(monkeypatch)
    appointment = _book(db, plantare, PHONE, NAME, 9)
    client.post("/api/demo/inbound", json={"phone": PHONE, "text": "ciao", "profile_name": NAME})
    memory_calendar().fail_next = True

    listed = client.get("/api/agenda", params={"month": "2026-12"})
    assert listed.status_code == 200
    assert listed.json()["appointments"][0]["client_name"] == appointment.display_code
    memory_calendar().fail_next = True
    conversations = client.get("/api/conversations")
    assert conversations.status_code == 200
    assert conversations.json()[0]["client_name"].startswith("Cliente #")
    _assert_db_has_no_pii(db)


def test_dashboard_falls_back_without_matching_event(client, db, plantare, monkeypatch):
    _enable_privacy_and_calendar(monkeypatch)
    appointment = _book(db, plantare, PHONE, NAME, 9)
    memory_calendar().events.pop(appointment.google_event_id, None)

    listed = client.get("/api/appointments", params={"month": "2026-12"}).json()
    assert listed[0]["client_name"] == appointment.display_code
    _assert_db_has_no_pii(db)
