from datetime import datetime, timedelta

from app.config import get_settings
from app.models import ReminderLog
from app.security import verify_twilio_signature
from app.schema_migrate import ensure_schema
from app.twilio_delivery import reset_delivery_poll_cache
from tests.conftest import ROME, make_appointment
from tests.test_reminders import _enable_twilio, _install_fake_twilio_client
from tests.test_twilio import _sign as _twilio_signature


def _log(db, appointment_id: int, sid: str = "SMdelivery1") -> ReminderLog:
    entry = ReminderLog(
        appointment_id=appointment_id,
        attempted_at=datetime.now(ROME),
        trigger="manuale_singolo",
        channel="twilio_template",
        outcome="inviato",
        provider_message_id=sid,
        delivery_status="queued",
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


def test_twilio_send_includes_status_callback_when_public_url_set(db, plantare, monkeypatch):
    _enable_twilio(monkeypatch, content_sid="HXstatus")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://studio.example")
    get_settings.cache_clear()
    calls: list = []
    _install_fake_twilio_client(monkeypatch, calls)
    appointment = make_appointment(db, plantare, datetime(2026, 12, 24, 15, 0, tzinfo=ROME), phone="393331110801")
    from app.reminders import send_one_reminder

    assert send_one_reminder(db, appointment, force=True, trigger="manuale_singolo") == "sent"
    assert calls[0]["data"]["StatusCallback"] == "https://studio.example/webhook/twilio/status"
    stored = db.query(ReminderLog).filter(ReminderLog.appointment_id == appointment.id).one()
    assert stored.provider_message_id == "SMreminder"
    assert stored.delivery_status == "queued"


def test_status_callback_rejects_bad_signature_and_advances_only_forward(client, db, plantare, monkeypatch):
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "twilio-secret")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://studio.example")
    get_settings.cache_clear()
    appointment = make_appointment(db, plantare, datetime(2026, 12, 24, 16, 0, tzinfo=ROME), phone="393331110802")
    entry = _log(db, appointment.id, "SMcallback")

    bad = client.post(
        "/webhook/twilio/status",
        data={"MessageSid": "SMcallback", "MessageStatus": "delivered"},
        headers={"X-Twilio-Signature": "nope"},
    )
    assert bad.status_code == 403

    def post_status(status: str, **extra):
        params = {"MessageSid": "SMcallback", "MessageStatus": status, **extra}
        url = "https://studio.example/webhook/twilio/status"
        signature = _twilio_signature("twilio-secret", url, params)
        return client.post("/webhook/twilio/status", data=params, headers={"X-Twilio-Signature": signature})

    assert post_status("sent").status_code == 204
    db.refresh(entry)
    assert entry.delivery_status == "sent"
    assert post_status("delivered").status_code == 204
    db.refresh(entry)
    assert entry.delivery_status == "delivered"
    assert post_status("queued").status_code == 204
    db.refresh(entry)
    assert entry.delivery_status == "delivered"


def test_status_callback_63016_writes_italian_hint(client, db, plantare, monkeypatch):
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "twilio-secret")
    get_settings.cache_clear()
    appointment = make_appointment(db, plantare, datetime(2026, 12, 24, 17, 0, tzinfo=ROME), phone="393331110803")
    entry = _log(db, appointment.id, "SM63016")
    params = {
        "MessageSid": "SM63016",
        "MessageStatus": "undelivered",
        "ErrorCode": "63016",
        "ErrorMessage": "Failed to send freeform message",
    }
    url = "http://testserver/webhook/twilio/status"
    signature = _twilio_signature("twilio-secret", url, params)
    response = client.post("/webhook/twilio/status", data=params, headers={"X-Twilio-Signature": signature})
    assert response.status_code == 204
    db.refresh(entry)
    assert entry.delivery_status == "undelivered"
    assert entry.error_code == "63016"
    assert "fuori dalla finestra di 24 ore" in entry.error_detail
    assert entry.outcome == "fallito"


def test_day_panel_polls_twilio_when_callback_missing(client, db, plantare, monkeypatch):
    _enable_twilio(monkeypatch)
    get_settings.cache_clear()
    reset_delivery_poll_cache()
    appointment = make_appointment(db, plantare, datetime(2026, 12, 24, 18, 0, tzinfo=ROME), phone="393331110804")
    entry = _log(db, appointment.id, "SMpoll")
    entry.attempted_at = datetime.now(ROME) - timedelta(hours=1)
    db.commit()
    calls: list = []

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url, auth=None):
            calls.append(url)
            return _PollResponse()

    class _PollResponse:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {"sid": "SMpoll", "status": "undelivered", "error_code": 63016, "error_message": "window"}

    monkeypatch.setattr("app.twilio_delivery.httpx.Client", FakeClient)
    first = client.get("/api/appointments", params={"day": "2026-12-24"})
    assert first.status_code == 200, first.text
    logs = first.json()[0]["reminder_logs"]
    assert logs[0]["delivery_status"] == "undelivered"
    assert logs[0]["error_code"] == "63016"
    assert "24 ore" in logs[0]["error_detail"]
    assert len(calls) == 1

    second = client.get("/api/appointments", params={"day": "2026-12-24"})
    assert second.status_code == 200
    assert len(calls) == 1


def test_ensure_schema_adds_delivery_columns(db):
    from app import database

    with database.engine.begin() as connection:
        connection.exec_driver_sql("ALTER TABLE reminder_logs DROP COLUMN delivery_status")
    ensure_schema(database.engine)
    columns = {column["name"] for column in __import__("sqlalchemy").inspect(database.engine).get_columns("reminder_logs")}
    assert "delivery_status" in columns
    assert "error_code" in columns
    assert "delivery_checked_at" in columns
