import json
from datetime import datetime, timedelta

import httpx

from app.calendar.factory import memory_calendar, reset_calendar_client
from app.config import get_settings
from app.models import Appointment, Conversation, Message
from app.privacy import clear_sessions, hash_phone
from app.reminders import (
    parse_twilio_content_variable_mapping,
    reminder_template_fields,
    run_due_reminders,
    select_due_appointments,
    twilio_reminder_content_variables,
)
from app.scheduling.booking import create_appointment, reschedule_appointment
from app.timeutils import format_datetime, format_day, format_time
from tests.conftest import FROZEN_NOW, ROME, make_appointment

PHONE = "393339990001"
NAME = "Elena Verdi"


def _due_start(hours: int = 10) -> datetime:
    return FROZEN_NOW + timedelta(hours=hours)


def _db_dump(db) -> str:
    chunks = []
    for row in db.query(Appointment).all():
        chunks.append(
            f"{row.phone}|{row.phone_hash}|{row.client_name}|{row.display_code}|{row.notes}|{row.google_event_id}"
        )
    for row in db.query(Conversation).all():
        chunks.append(f"{row.phone}|{row.phone_hash}|{row.client_name}|{row.profile_name}|{row.display_code}")
    for row in db.query(Message).all():
        chunks.append(f"{row.phone}|{row.body}|{row.payload}")
    return "\n".join(chunks)


def test_selects_only_confirmed_due_appointments_without_reminder(db, plantare):
    due = make_appointment(db, plantare, _due_start(10), phone="393331110101")
    too_far = make_appointment(db, plantare, _due_start(22), phone="393331110102")
    cancelled = make_appointment(db, plantare, _due_start(8), phone="393331110103")
    cancelled.status = "cancelled"
    already = make_appointment(db, plantare, _due_start(6), phone="393331110104")
    already.reminder_sent_at = FROZEN_NOW
    past = make_appointment(db, plantare, FROZEN_NOW - timedelta(hours=1), phone="393331110105")
    db.commit()

    selected = select_due_appointments(db, now=FROZEN_NOW)
    ids = {item.id for item in selected}
    assert due.id in ids
    assert too_far.id not in ids
    assert cancelled.id not in ids
    assert already.id not in ids
    assert past.id not in ids


def test_include_tomorrow_adds_next_day_outside_window(db, plantare):
    tomorrow = make_appointment(
        db,
        plantare,
        datetime(2026, 12, 24, 10, 0, tzinfo=ROME),
        phone="393331110106",
    )
    selected = select_due_appointments(db, now=FROZEN_NOW)
    assert tomorrow.id not in {item.id for item in selected}
    with_tomorrow = select_due_appointments(db, now=FROZEN_NOW, include_tomorrow=True)
    assert tomorrow.id in {item.id for item in with_tomorrow}


def test_second_run_does_not_resend(db, plantare):
    appointment = make_appointment(db, plantare, _due_start(5), phone="393331110107")
    first = run_due_reminders(db, now=FROZEN_NOW)
    second = run_due_reminders(db, now=FROZEN_NOW)
    db.refresh(appointment)
    assert first.sent == 1
    assert second.sent == 0
    assert appointment.reminder_sent_at is not None
    messages = db.query(Message).filter(Message.phone == "393331110107", Message.direction == "outbound").all()
    assert len(messages) == 1


def test_reschedule_resets_reminder_sent_at(db, plantare):
    appointment = create_appointment(
        db,
        phone="393331110108",
        client_name="Sara",
        service_id=plantare.id,
        start_at=datetime(2026, 12, 23, 18, 0, tzinfo=ROME),
        now=FROZEN_NOW,
    )
    run_due_reminders(db, now=FROZEN_NOW)
    db.refresh(appointment)
    assert appointment.reminder_sent_at is not None

    moved = reschedule_appointment(
        db,
        appointment.id,
        datetime(2026, 12, 24, 11, 0, tzinfo=ROME),
        phone="393331110108",
        now=FROZEN_NOW,
    )
    assert moved.reminder_sent_at is None


def test_demo_mode_writes_reminder_to_messages(db, plantare, monkeypatch):
    monkeypatch.setenv("PRIVACY_MINIMAL_DB", "true")
    monkeypatch.setenv("GOOGLE_CALENDAR_ENABLED", "false")
    get_settings.cache_clear()
    appointment = create_appointment(
        db,
        phone=PHONE,
        client_name=NAME,
        service_id=plantare.id,
        start_at=_due_start(4),
        now=FROZEN_NOW,
    )
    result = run_due_reminders(db, now=FROZEN_NOW)
    db.refresh(appointment)
    assert result.sent == 1
    assert appointment.reminder_sent_at is not None
    stored = db.query(Message).filter(Message.phone == appointment.phone, Message.direction == "outbound").all()
    assert stored
    assert "Promemoria:" in stored[-1].body
    assert plantare.name in stored[-1].body
    assert "MENU" in stored[-1].body
    dump = _db_dump(db)
    assert PHONE not in dump
    assert NAME not in dump


def test_privacy_calendar_extracts_phone_without_persisting_pii(db, plantare, monkeypatch):
    monkeypatch.setenv("PRIVACY_MINIMAL_DB", "true")
    monkeypatch.setenv("PRIVACY_HASH_PEPPER", "test-pepper")
    monkeypatch.setenv("GOOGLE_CALENDAR_ENABLED", "true")
    monkeypatch.setenv("GOOGLE_CALENDAR_ADAPTER", "memory")
    monkeypatch.setenv("WHATSAPP_MODE", "cloud_api")
    monkeypatch.setenv("META_ACCESS_TOKEN", "token")
    monkeypatch.setenv("META_PHONE_NUMBER_ID", "123")
    get_settings.cache_clear()
    reset_calendar_client()
    clear_sessions()

    appointment = create_appointment(
        db,
        phone=PHONE,
        client_name=NAME,
        service_id=plantare.id,
        start_at=_due_start(7),
        now=FROZEN_NOW,
    )
    event = memory_calendar().events[appointment.google_event_id]
    assert event["extendedProperties"]["private"]["client_phone"] == PHONE
    clear_sessions()

    sent: list[tuple[str, str]] = []

    def fake_send(self, phone, message):
        sent.append((phone, message.body))
        return {"ok": True}

    monkeypatch.setattr("app.whatsapp.cloud.CloudApiTransport.send", fake_send)
    result = run_due_reminders(db, now=FROZEN_NOW)
    db.refresh(appointment)
    assert result.sent == 1
    assert sent and sent[0][0] == PHONE
    assert appointment.phone == hash_phone(PHONE)
    dump = _db_dump(db)
    assert PHONE not in dump
    assert NAME not in dump
    assert appointment.reminder_sent_at is not None


def test_privacy_without_calendar_skips_in_cloud_mode(db, plantare, monkeypatch):
    monkeypatch.setenv("PRIVACY_MINIMAL_DB", "true")
    monkeypatch.setenv("GOOGLE_CALENDAR_ENABLED", "false")
    monkeypatch.setenv("WHATSAPP_MODE", "cloud_api")
    get_settings.cache_clear()
    appointment = create_appointment(
        db,
        phone=PHONE,
        client_name=NAME,
        service_id=plantare.id,
        start_at=_due_start(3),
        now=FROZEN_NOW,
    )
    result = run_due_reminders(db, now=FROZEN_NOW)
    db.refresh(appointment)
    assert result.skipped == 1
    assert result.sent == 0
    assert appointment.reminder_sent_at is None


def test_cloud_api_uses_template_payload_when_configured(db, plantare, monkeypatch):
    monkeypatch.setenv("WHATSAPP_MODE", "cloud_api")
    monkeypatch.setenv("PRIVACY_MINIMAL_DB", "false")
    monkeypatch.setenv("META_ACCESS_TOKEN", "token")
    monkeypatch.setenv("META_PHONE_NUMBER_ID", "12345")
    monkeypatch.setenv("WHATSAPP_REMINDER_TEMPLATE_NAME", "promemoria_appuntamento")
    monkeypatch.setenv("WHATSAPP_REMINDER_TEMPLATE_LANG", "it")
    get_settings.cache_clear()

    appointment = make_appointment(db, plantare, _due_start(9), phone="393331110109")
    calls: list[dict] = []

    class FakeResponse:
        status_code = 200
        text = "{}"

        def json(self):
            return {"messages": [{"id": "wamid.REMINDER"}]}

        def raise_for_status(self):
            return None

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, json=None, headers=None):
            calls.append({"url": url, "json": json, "headers": headers})
            return FakeResponse()

    monkeypatch.setattr("app.whatsapp.cloud.httpx.Client", FakeClient)
    result = run_due_reminders(db, now=FROZEN_NOW)
    db.refresh(appointment)
    assert result.sent == 1
    assert calls
    payload = calls[0]["json"]
    assert payload["type"] == "template"
    assert payload["to"] == "393331110109"
    assert payload["template"]["name"] == "promemoria_appuntamento"
    assert payload["template"]["language"]["code"] == "it"
    parameters = payload["template"]["components"][0]["parameters"]
    assert parameters[0]["text"] == plantare.name
    assert parameters[2]["text"] == "17:00"


def test_failed_send_does_not_mark_reminder(db, plantare, monkeypatch):
    monkeypatch.setenv("WHATSAPP_MODE", "twilio_sandbox")
    monkeypatch.setenv("PRIVACY_MINIMAL_DB", "false")
    get_settings.cache_clear()
    appointment = make_appointment(db, plantare, _due_start(4), phone="393331110110")

    def boom(self, phone, message):
        raise RuntimeError("invio fallito")

    monkeypatch.setattr("app.whatsapp.twilio.TwilioTransport.send", boom)
    result = run_due_reminders(db, now=FROZEN_NOW)
    db.refresh(appointment)
    assert result.failed == 1
    assert appointment.reminder_sent_at is None


def test_settings_expose_reminder_configuration(client, monkeypatch):
    settings = client.get("/api/settings")
    assert settings.status_code == 200
    body = settings.json()
    assert body["reminders_enabled"] is False
    assert body["reminder_hours_before"] == 20

    monkeypatch.setenv("REMINDERS_ENABLED", "true")
    monkeypatch.setenv("REMINDER_HOURS_BEFORE", "16")
    get_settings.cache_clear()
    updated = client.get("/api/settings").json()
    assert updated["reminders_enabled"] is True
    assert updated["reminder_hours_before"] == 16


def test_reminders_run_endpoint(client, db, plantare, monkeypatch):
    monkeypatch.setattr("app.reminders.now_local", lambda: FROZEN_NOW)
    due = make_appointment(db, plantare, _due_start(5), phone="393331110111")
    tomorrow = make_appointment(
        db,
        plantare,
        datetime(2026, 12, 24, 11, 0, tzinfo=ROME),
        phone="393331110112",
    )

    first = client.post("/api/reminders/run")
    assert first.status_code == 200
    body = first.json()
    assert body["sent"] == 1
    assert body["hours_before"] == 20
    db.refresh(due)
    db.refresh(tomorrow)
    assert due.reminder_sent_at is not None
    assert tomorrow.reminder_sent_at is None

    listed = client.get("/api/appointments", params={"day": "2026-12-23"}).json()
    match = next(item for item in listed if item["id"] == due.id)
    assert match["reminder_sent_at"]

    second = client.post("/api/reminders/run", params={"include_tomorrow": True})
    assert second.status_code == 200
    assert second.json()["sent"] == 1
    db.refresh(tomorrow)
    assert tomorrow.reminder_sent_at is not None

    third = client.post("/api/reminders/run", params={"include_tomorrow": True})
    assert third.json()["sent"] == 0


class _FakeTwilioResponse:
    def __init__(self, status_code: int = 201, payload: dict | None = None, text: str = "{}"):
        self.status_code = status_code
        self._payload = payload or {"sid": "SMreminder"}
        self.text = text
        self.request = httpx.Request("POST", "https://api.twilio.com/Messages.json")

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(
                f"HTTP {self.status_code}",
                request=self.request,
                response=httpx.Response(self.status_code, request=self.request, text=self.text),
            )


def _install_fake_twilio_client(monkeypatch, calls: list, *, status_code: int = 201, text: str = "{}"):
    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, data=None, auth=None):
            calls.append({"url": url, "data": data, "auth": auth})
            if status_code >= 400:
                return _FakeTwilioResponse(status_code=status_code, text=text)
            return _FakeTwilioResponse()

    monkeypatch.setattr("app.whatsapp.twilio.httpx.Client", FakeClient)


def _enable_twilio(monkeypatch, *, content_sid: str = "", variables: str | None = None) -> None:
    monkeypatch.setenv("WHATSAPP_MODE", "twilio_sandbox")
    monkeypatch.setenv("PRIVACY_MINIMAL_DB", "false")
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "ACtestsid")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "twilio-secret")
    monkeypatch.setenv("TWILIO_WHATSAPP_FROM", "whatsapp:+491588860000")
    if content_sid:
        monkeypatch.setenv("TWILIO_REMINDER_CONTENT_SID", content_sid)
    else:
        monkeypatch.delenv("TWILIO_REMINDER_CONTENT_SID", raising=False)
    if variables is not None:
        monkeypatch.setenv("TWILIO_REMINDER_CONTENT_VARIABLES", variables)
    get_settings.cache_clear()


def test_twilio_reminder_template_fields_are_italian(db, plantare):
    appointment = make_appointment(db, plantare, _due_start(9), phone="393331110113")
    fields = reminder_template_fields(appointment)
    local_start = _due_start(9)
    assert fields["date"] == format_day(local_start.date())
    assert fields["time"] == format_time(local_start)
    assert fields["service"] == plantare.name
    assert fields["studio"] == get_settings().studio_name
    assert fields["datetime"] == format_datetime(local_start)
    assert "dicembre" in fields["date"]
    assert fields["time"] == "17:00"


def test_twilio_content_variable_mapping_defaults_and_custom(db, plantare, monkeypatch):
    appointment = make_appointment(db, plantare, _due_start(9), phone="393331110114")
    assert parse_twilio_content_variable_mapping("") == {"1": "date", "2": "time"}
    mapped = twilio_reminder_content_variables(appointment)
    assert mapped == {
        "1": format_day(_due_start(9).date()),
        "2": "17:00",
    }

    monkeypatch.setenv(
        "TWILIO_REMINDER_CONTENT_VARIABLES",
        '{"1":"service","2":"datetime","3":"studio"}',
    )
    get_settings.cache_clear()
    custom = twilio_reminder_content_variables(appointment)
    assert custom["1"] == plantare.name
    assert custom["2"] == format_datetime(_due_start(9))
    assert custom["3"] == get_settings().studio_name


def test_twilio_reminder_uses_content_sid_payload(db, plantare, monkeypatch):
    _enable_twilio(monkeypatch, content_sid="HXreminder123")
    appointment = make_appointment(db, plantare, _due_start(9), phone="whatsapp:+393331110115")
    calls: list[dict] = []
    _install_fake_twilio_client(monkeypatch, calls)

    result = run_due_reminders(db, now=FROZEN_NOW)
    db.refresh(appointment)
    assert result.sent == 1
    assert appointment.reminder_sent_at is not None
    assert len(calls) == 1
    payload = calls[0]["data"]
    assert payload["From"] == "whatsapp:+491588860000"
    assert payload["To"] == "whatsapp:+393331110115"
    assert payload["ContentSid"] == "HXreminder123"
    assert "Body" not in payload
    variables = json.loads(payload["ContentVariables"])
    assert variables["1"] == format_day(_due_start(9).date())
    assert variables["2"] == "17:00"
    assert calls[0]["auth"] == ("ACtestsid", "twilio-secret")


def test_twilio_reminder_custom_variable_mapping_in_payload(db, plantare, monkeypatch):
    _enable_twilio(
        monkeypatch,
        content_sid="HXcustom",
        variables='{"1":"service","2":"time","3":"studio"}',
    )
    make_appointment(db, plantare, _due_start(9), phone="393331110116")
    calls: list[dict] = []
    _install_fake_twilio_client(monkeypatch, calls)

    result = run_due_reminders(db, now=FROZEN_NOW)
    assert result.sent == 1
    variables = json.loads(calls[0]["data"]["ContentVariables"])
    assert variables == {"1": plantare.name, "2": "17:00", "3": get_settings().studio_name}


def test_twilio_reminder_falls_back_to_body_when_content_sid_unset(db, plantare, monkeypatch):
    _enable_twilio(monkeypatch)
    appointment = make_appointment(db, plantare, _due_start(4), phone="393331110117")
    calls: list[dict] = []
    _install_fake_twilio_client(monkeypatch, calls)

    result = run_due_reminders(db, now=FROZEN_NOW)
    db.refresh(appointment)
    assert result.sent == 1
    assert appointment.reminder_sent_at is not None
    payload = calls[0]["data"]
    assert "Body" in payload
    assert "Promemoria:" in payload["Body"]
    assert "ContentSid" not in payload
    assert "ContentVariables" not in payload
    assert payload["To"] == "whatsapp:+393331110117"


def test_twilio_400_does_not_mark_reminder_sent(db, plantare, monkeypatch, caplog):
    _enable_twilio(monkeypatch, content_sid="HXreminder123")
    appointment = make_appointment(db, plantare, _due_start(5), phone="393331110118")
    calls: list[dict] = []
    error_body = '{"code":21654,"message":"ContentSid Required"}'
    _install_fake_twilio_client(monkeypatch, calls, status_code=400, text=error_body)

    with caplog.at_level("ERROR"):
        result = run_due_reminders(db, now=FROZEN_NOW)
    db.refresh(appointment)
    assert result.failed == 1
    assert result.sent == 0
    assert appointment.reminder_sent_at is None
    assert "Invio Twilio fallito (400)" in caplog.text
    assert "21654" in caplog.text
    assert "ContentSid Required" in caplog.text


def test_twilio_privacy_calendar_resolves_phone_for_reminder(db, plantare, monkeypatch):
    monkeypatch.setenv("PRIVACY_MINIMAL_DB", "true")
    monkeypatch.setenv("PRIVACY_HASH_PEPPER", "test-pepper")
    monkeypatch.setenv("GOOGLE_CALENDAR_ENABLED", "true")
    monkeypatch.setenv("GOOGLE_CALENDAR_ADAPTER", "memory")
    monkeypatch.setenv("WHATSAPP_MODE", "twilio_sandbox")
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "ACtestsid")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "twilio-secret")
    monkeypatch.setenv("TWILIO_REMINDER_CONTENT_SID", "HXprivacy")
    get_settings.cache_clear()
    reset_calendar_client()
    clear_sessions()

    appointment = create_appointment(
        db,
        phone=PHONE,
        client_name=NAME,
        service_id=plantare.id,
        start_at=_due_start(7),
        now=FROZEN_NOW,
    )
    clear_sessions()
    calls: list[dict] = []
    _install_fake_twilio_client(monkeypatch, calls)

    result = run_due_reminders(db, now=FROZEN_NOW)
    db.refresh(appointment)
    assert result.sent == 1
    assert calls[0]["data"]["To"] == f"whatsapp:+{PHONE}"
    assert appointment.phone == hash_phone(PHONE)
    assert appointment.reminder_sent_at is not None


def test_twilio_privacy_without_calendar_skips_reminder(db, plantare, monkeypatch):
    monkeypatch.setenv("PRIVACY_MINIMAL_DB", "true")
    monkeypatch.setenv("GOOGLE_CALENDAR_ENABLED", "false")
    monkeypatch.setenv("WHATSAPP_MODE", "twilio_sandbox")
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "ACtestsid")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "twilio-secret")
    get_settings.cache_clear()
    appointment = create_appointment(
        db,
        phone=PHONE,
        client_name=NAME,
        service_id=plantare.id,
        start_at=_due_start(3),
        now=FROZEN_NOW,
    )
    result = run_due_reminders(db, now=FROZEN_NOW)
    db.refresh(appointment)
    assert result.skipped == 1
    assert result.sent == 0
    assert appointment.reminder_sent_at is None


def test_twilio_reminders_run_endpoint_sends_content_sid(client, db, plantare, monkeypatch):
    _enable_twilio(monkeypatch, content_sid="HXendpoint")
    monkeypatch.setattr("app.reminders.now_local", lambda: FROZEN_NOW)
    due = make_appointment(db, plantare, _due_start(5), phone="393331110119")
    calls: list[dict] = []
    _install_fake_twilio_client(monkeypatch, calls)

    response = client.post("/api/reminders/run")
    assert response.status_code == 200
    body = response.json()
    assert body["sent"] == 1
    assert body["failed"] == 0
    db.refresh(due)
    assert due.reminder_sent_at is not None
    assert calls[0]["data"]["ContentSid"] == "HXendpoint"
    assert "Body" not in calls[0]["data"]
