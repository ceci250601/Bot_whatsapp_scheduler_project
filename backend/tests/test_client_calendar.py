from datetime import datetime, timezone
from urllib.parse import parse_qs, unquote, urlparse

from app.client_calendar import (
    build_ics,
    google_calendar_url,
    parse_calendar_token,
    sign_calendar_token,
)
from app.config import get_settings
from app.inbound import process_incoming
from app.models import Appointment, Conversation, Message
from app.privacy import hash_phone
from app.scheduling.booking import cancel_appointment
from tests.conftest import FROZEN_NOW, ROME, make_appointment

PHONE = "393338880001"
NAME = "Francesca Neri"


def _enable_public_ics(monkeypatch, base: str = "https://studio.example") -> None:
    monkeypatch.setenv("CALENDAR_LINK_ENABLED", "true")
    monkeypatch.setenv("PUBLIC_BASE_URL", base)
    monkeypatch.setenv("STUDIO_ADDRESS", "Via Roma 10, Milano")
    monkeypatch.setenv("CALENDAR_ALERT_HOURS_BEFORE", "24")
    monkeypatch.setenv("CALENDAR_LINK_SECRET", "test-calendar-secret")
    get_settings.cache_clear()


def _google_params(url: str) -> dict[str, list[str]]:
    parsed = urlparse(url)
    assert parsed.scheme == "https"
    assert parsed.netloc == "calendar.google.com"
    assert parsed.path == "/calendar/render"
    return parse_qs(parsed.query)


def test_google_link_uses_utc_and_encodes_text(db, plantare, monkeypatch):
    _enable_public_ics(monkeypatch)
    monkeypatch.setenv("STUDIO_NAME", "Studio Luna & Fiori")
    get_settings.cache_clear()
    start = datetime(2026, 12, 24, 10, 0, tzinfo=ROME)
    appointment = make_appointment(db, plantare, start, phone=PHONE)

    url = google_calendar_url(appointment)
    params = _google_params(url)
    assert params["action"] == ["TEMPLATE"]
    assert params["dates"] == ["20261224T090000Z/20261224T095000Z"]
    assert params["ctz"] == ["Europe/Rome"]
    assert "Studio Luna & Fiori" in unquote(params["text"][0])
    assert "Riflessologia plantare" in unquote(params["text"][0])
    assert params["location"] == ["Via Roma 10, Milano"]
    assert "Studio%20Luna" in url or "Studio+Luna" in url
    assert "%26" in url
    assert NAME not in url
    assert PHONE not in url
    local = appointment.start_at.astimezone(ROME)
    assert local.hour == 10
    assert appointment.start_at.astimezone(timezone.utc).hour == 9


def test_google_link_summer_dst_converts_to_utc(db, plantare, monkeypatch):
    _enable_public_ics(monkeypatch)
    start = datetime(2026, 7, 15, 10, 0, tzinfo=ROME)
    appointment = make_appointment(db, plantare, start, phone=PHONE)
    params = _google_params(google_calendar_url(appointment))
    # 15 luglio 2026 è CEST (UTC+2): 10:00 Roma = 08:00 UTC
    assert params["dates"] == ["20260715T080000Z/20260715T085000Z"]


def test_ics_contains_valarm_and_no_pii(db, plantare, monkeypatch):
    _enable_public_ics(monkeypatch)
    start = datetime(2026, 12, 24, 10, 0, tzinfo=ROME)
    appointment = make_appointment(db, plantare, start, phone=PHONE)
    appointment.client_name = NAME
    db.commit()

    ics = build_ics(appointment, now=datetime(2026, 12, 23, 8, 0, tzinfo=timezone.utc))
    unfolded = ics.replace("\r\n ", "")
    assert "BEGIN:VCALENDAR" in unfolded
    assert "BEGIN:VEVENT" in unfolded
    assert "DTSTART:20261224T090000Z" in unfolded
    assert "DTEND:20261224T095000Z" in unfolded
    assert "BEGIN:VALARM" in unfolded
    assert "TRIGGER:-PT24H" in unfolded
    assert "LOCATION:Via Roma 10\\, Milano" in unfolded
    assert NAME not in unfolded
    assert PHONE not in unfolded
    assert "Maria Rossi" not in unfolded
    assert "Cliente:" not in unfolded
    assert "Telefono:" not in unfolded


def test_ics_endpoint_serves_file_and_rejects_bad_token(client, db, plantare, monkeypatch):
    _enable_public_ics(monkeypatch)
    start = datetime(2026, 12, 24, 10, 0, tzinfo=ROME)
    appointment = make_appointment(db, plantare, start, phone=PHONE)
    token = sign_calendar_token(appointment.id)

    ok = client.get(f"/calendar/{token}.ics")
    assert ok.status_code == 200
    assert "text/calendar" in ok.headers["content-type"]
    assert "BEGIN:VALARM" in ok.text
    assert "TRIGGER:-PT24H" in ok.text
    assert NAME not in ok.text
    assert PHONE not in ok.text

    bad = client.get("/calendar/1-deadbeef.ics")
    assert bad.status_code == 404
    tampered = client.get(f"/calendar/{appointment.id}-{'0' * 64}.ics")
    assert tampered.status_code == 404
    missing = client.get("/calendar/not-a-token.ics")
    assert missing.status_code == 404
    assert parse_calendar_token("nope") is None


def test_ics_endpoint_404_after_cancel(client, db, plantare, monkeypatch):
    _enable_public_ics(monkeypatch)
    start = datetime(2026, 12, 24, 10, 0, tzinfo=ROME)
    appointment = make_appointment(db, plantare, start, phone=PHONE)
    token = sign_calendar_token(appointment.id)
    cancel_appointment(db, appointment.id, phone=PHONE)
    response = client.get(f"/calendar/{token}.ics")
    assert response.status_code == 404


def test_booking_and_reschedule_include_calendar_links_cancel_does_not(db, plantare, monkeypatch):
    _enable_public_ics(monkeypatch)

    def send(text="", interactive_id=None):
        return process_incoming(
            db,
            phone=PHONE,
            text=text,
            interactive_id=interactive_id,
            profile_name=NAME,
            now=FROZEN_NOW,
            deliver=False,
        )

    send(interactive_id="menu_book")
    send(interactive_id=f"service_{plantare.id}")
    send(interactive_id="day_2026-12-24")
    send(interactive_id="time_10:00")
    send(NAME)
    booked = send(interactive_id="confirm_yes")
    confirmation = next(reply.body for reply in booked if "confermata" in reply.body.lower())
    assert "Aggiungi al calendario" in confirmation
    assert "calendar.google.com/calendar/render" in confirmation
    assert "https://studio.example/calendar/" in confirmation
    assert ".ics" in confirmation
    appointment = db.query(Appointment).filter(Appointment.phone == PHONE).one()
    token = sign_calendar_token(appointment.id)
    assert token in confirmation

    send(interactive_id="menu_move")
    send(interactive_id=f"move_{appointment.id}")
    send(interactive_id="day_2026-12-24")
    send(interactive_id="time_11:00")
    moved = send(interactive_id="confirm_yes")
    moved_body = next(reply.body for reply in moved if "spostato" in reply.body.lower())
    assert "Aggiungi al calendario" in moved_body
    assert "calendar.google.com/calendar/render" in moved_body
    db.refresh(appointment)
    params = _google_params(google_calendar_url(appointment))
    assert params["dates"][0].startswith("20261224T100000Z/")

    send(interactive_id="menu_cancel")
    send(interactive_id=f"cancel_{appointment.id}")
    cancelled = send(interactive_id="confirm_yes")
    cancel_body = next(reply.body for reply in cancelled if "annullato" in reply.body.lower())
    assert "Aggiungi al calendario" not in cancel_body
    assert "calendar.google.com" not in cancel_body
    assert ".ics" not in cancel_body


def test_google_link_without_public_base_url(db, plantare, monkeypatch):
    monkeypatch.setenv("CALENDAR_LINK_ENABLED", "true")
    monkeypatch.setenv("PUBLIC_BASE_URL", "")
    get_settings.cache_clear()
    start = datetime(2026, 12, 24, 10, 0, tzinfo=ROME)
    appointment = make_appointment(db, plantare, start, phone=PHONE)

    replies = process_incoming(
        db,
        phone=PHONE,
        text="",
        interactive_id="menu_mine",
        now=FROZEN_NOW,
        deliver=False,
    )
    assert replies
    from app.client_calendar import calendar_links_block

    block = calendar_links_block(appointment)
    assert "calendar.google.com" in block
    assert ".ics" not in block


def test_disabled_calendar_links_are_omitted(db, plantare, monkeypatch):
    monkeypatch.setenv("CALENDAR_LINK_ENABLED", "false")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://studio.example")
    get_settings.cache_clear()
    start = datetime(2026, 12, 24, 9, 0, tzinfo=ROME)
    make_appointment(db, plantare, start, phone=PHONE)
    process_incoming(db, phone=PHONE, interactive_id="menu_move", now=FROZEN_NOW, deliver=False)
    appointment = db.query(Appointment).filter(Appointment.phone == PHONE).one()
    process_incoming(
        db,
        phone=PHONE,
        interactive_id=f"move_{appointment.id}",
        now=FROZEN_NOW,
        deliver=False,
    )
    process_incoming(db, phone=PHONE, interactive_id="day_2026-12-24", now=FROZEN_NOW, deliver=False)
    process_incoming(db, phone=PHONE, interactive_id="time_11:00", now=FROZEN_NOW, deliver=False)
    moved = process_incoming(
        db,
        phone=PHONE,
        interactive_id="confirm_yes",
        now=FROZEN_NOW,
        deliver=False,
    )
    body = next(reply.body for reply in moved if "spostato" in reply.body.lower())
    assert "Aggiungi al calendario" not in body
    assert "calendar.google.com" not in body


def test_privacy_calendar_invite_has_no_pii(client, db, plantare, monkeypatch):
    monkeypatch.setenv("PRIVACY_MINIMAL_DB", "true")
    monkeypatch.setenv("PRIVACY_HASH_PEPPER", "test-pepper")
    _enable_public_ics(monkeypatch)
    client.post("/api/demo/inbound", json={"phone": PHONE, "text": "ciao", "profile_name": NAME})
    client.post("/api/demo/inbound", json={"phone": PHONE, "interactive_id": "menu_book"})
    client.post("/api/demo/inbound", json={"phone": PHONE, "interactive_id": f"service_{plantare.id}"})
    client.post("/api/demo/inbound", json={"phone": PHONE, "interactive_id": "day_2026-12-24"})
    client.post("/api/demo/inbound", json={"phone": PHONE, "interactive_id": "time_10:00"})
    client.post("/api/demo/inbound", json={"phone": PHONE, "text": NAME})
    confirm = client.post("/api/demo/inbound", json={"phone": PHONE, "interactive_id": "confirm_yes"})
    assert confirm.status_code == 200

    appointment = db.query(Appointment).one()
    assert appointment.phone == hash_phone(PHONE)
    token = sign_calendar_token(appointment.id)
    ics = client.get(f"/calendar/{token}.ics")
    assert ics.status_code == 200
    assert NAME not in ics.text
    assert PHONE not in ics.text
    url = google_calendar_url(appointment)
    assert NAME not in url
    assert PHONE not in url

    dump_parts = []
    for row in db.query(Appointment).all():
        dump_parts.append(f"{row.phone}|{row.client_name}|{row.notes}")
    for row in db.query(Conversation).all():
        dump_parts.append(f"{row.phone}|{row.client_name}|{row.profile_name}")
    for row in db.query(Message).all():
        dump_parts.append(f"{row.phone}|{row.body}")
    dump = "\n".join(dump_parts)
    assert PHONE not in dump
    assert NAME not in dump
    history = client.get(f"/api/conversations/{PHONE}/messages").json()
    confirmation = next(item["body"] for item in history if "confermata" in (item["body"] or "").lower())
    assert "Aggiungi al calendario" in confirmation
    assert "https://studio.example/calendar/" in confirmation
    assert ".ics" in confirmation
    assert "[numero]" not in confirmation
    assert NAME not in confirmation
    assert PHONE not in confirmation


def test_privacy_keeps_calendar_urls_with_ip_base(client, db, plantare, monkeypatch):
    monkeypatch.setenv("PRIVACY_MINIMAL_DB", "true")
    monkeypatch.setenv("PRIVACY_HASH_PEPPER", "test-pepper")
    _enable_public_ics(monkeypatch, base="http://127.0.0.1:5173")
    client.post("/api/demo/inbound", json={"phone": PHONE, "text": "ciao", "profile_name": NAME})
    client.post("/api/demo/inbound", json={"phone": PHONE, "interactive_id": "menu_book"})
    client.post("/api/demo/inbound", json={"phone": PHONE, "interactive_id": f"service_{plantare.id}"})
    client.post("/api/demo/inbound", json={"phone": PHONE, "interactive_id": "day_2026-12-24"})
    client.post("/api/demo/inbound", json={"phone": PHONE, "interactive_id": "time_10:00"})
    client.post("/api/demo/inbound", json={"phone": PHONE, "text": NAME})
    client.post("/api/demo/inbound", json={"phone": PHONE, "interactive_id": "confirm_yes"})
    history = client.get(f"/api/conversations/{PHONE}/messages").json()
    confirmation = next(item["body"] for item in history if "confermata" in (item["body"] or "").lower())
    assert "http://127.0.0.1:5173/calendar/" in confirmation
    assert "[numero]" not in confirmation
    appointment = db.query(Appointment).one()
    token = sign_calendar_token(appointment.id)
    ics = client.get(f"/calendar/{token}.ics")
    assert ics.status_code == 200
    assert "BEGIN:VCALENDAR" in ics.text
