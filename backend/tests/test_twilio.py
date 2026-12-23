import base64
import hashlib
import hmac

from app.config import get_settings
from app.models import Appointment, Conversation, Message
from app.phones import normalize_phone, strip_whatsapp_prefix
from app.security import verify_twilio_signature
from app.whatsapp.types import list_message


def _sign(token: str, url: str, params: dict[str, str]) -> str:
    payload = url + "".join(f"{key}{params[key]}" for key in sorted(params))
    digest = hmac.new(token.encode(), payload.encode(), hashlib.sha1).digest()
    return base64.b64encode(digest).decode()


def test_strip_whatsapp_prefix_and_normalize():
    assert strip_whatsapp_prefix("whatsapp:+393331110001") == "+393331110001"
    assert normalize_phone("whatsapp:+39 333 111 0001") == "393331110001"


def test_plain_text_numbers_interactive_options():
    message = list_message(
        "Come posso aiutarti?",
        [("menu_book", "Prenota appuntamento", "Scegli servizio")],
        button="Apri menu",
    )
    text = message.as_plain_text()
    assert "1. Prenota appuntamento" in text
    assert "Rispondi con il numero" in text
    assert message.choice_map()["1"] == "menu_book"


def test_twilio_webhook_returns_numbered_twiml(client, db, monkeypatch):
    monkeypatch.setenv("WHATSAPP_MODE", "twilio_sandbox")
    monkeypatch.delenv("TWILIO_ACCOUNT_SID", raising=False)
    monkeypatch.delenv("TWILIO_AUTH_TOKEN", raising=False)
    get_settings.cache_clear()
    response = client.post(
        "/webhook/twilio",
        data={
            "From": "whatsapp:+393331110001",
            "To": "whatsapp:+14155238886",
            "Body": "ciao",
            "MessageSid": "SMTEST1",
            "ProfileName": "Maria Rossi",
        },
    )
    assert response.status_code == 200
    assert "application/xml" in response.headers["content-type"]
    assert "<Response>" in response.text
    assert "<Message>" in response.text
    assert "1. Prenota appuntamento" in response.text
    conversation = db.get(Conversation, "393331110001")
    assert conversation is not None
    assert conversation.state_payload.get("_choices", {}).get("1") == "menu_book"
    inbound = db.query(Message).filter(Message.phone == "393331110001", Message.direction == "inbound").all()
    assert len(inbound) == 1


def test_twilio_webhook_falls_back_to_twiml_without_rest_credentials(client, monkeypatch):
    monkeypatch.setenv("WHATSAPP_MODE", "twilio_sandbox")
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "ACtestsid")
    monkeypatch.delenv("TWILIO_AUTH_TOKEN", raising=False)
    get_settings.cache_clear()
    response = client.post(
        "/webhook/twilio",
        data={"From": "whatsapp:+393337770007", "Body": "ciao", "MessageSid": "SMFALLBACK"},
    )
    assert response.status_code == 200
    assert "<Message>" in response.text
    assert "1. Prenota appuntamento" in response.text
    get_settings.cache_clear()


class _FakeTwilioResponse:
    def __init__(self, status_code: int = 201, payload: dict | None = None, text: str = "{}"):
        self.status_code = status_code
        self._payload = payload or {"sid": "SMoutbound"}
        self.text = text

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


def _install_fake_twilio_client(monkeypatch, calls: list, *, status_code: int = 201):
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
                return _FakeTwilioResponse(status_code=status_code, text="send failed")
            return _FakeTwilioResponse()

    monkeypatch.setattr("app.whatsapp.twilio.httpx.Client", FakeClient)


def test_twilio_webhook_sends_via_rest_when_credentials_configured(client, db, monkeypatch, caplog):
    token = "twilio-secret"
    sid = "ACtestsid"
    monkeypatch.setenv("WHATSAPP_MODE", "twilio_sandbox")
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", sid)
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", token)
    get_settings.cache_clear()

    calls: list[dict] = []
    _install_fake_twilio_client(monkeypatch, calls)

    params = {
        "From": "whatsapp:+393336660006",
        "To": "whatsapp:+14155238886",
        "Body": "ciao",
        "MessageSid": "SMREST1",
        "ProfileName": "Maria Rossi",
    }
    url = "http://testserver/webhook/twilio"
    signature = _sign(token, url, params)
    with caplog.at_level("ERROR"):
        response = client.post("/webhook/twilio", data=params, headers={"X-Twilio-Signature": signature})

    assert response.status_code == 200
    assert "application/xml" in response.headers["content-type"]
    assert response.text == '<?xml version="1.0" encoding="UTF-8"?><Response></Response>'
    assert "<Message>" not in response.text
    assert len(calls) == 1
    assert calls[0]["url"] == f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"
    assert calls[0]["data"]["To"] == "whatsapp:+393336660006"
    assert calls[0]["data"]["From"] == "whatsapp:+14155238886"
    assert "1. Prenota appuntamento" in calls[0]["data"]["Body"]
    assert calls[0]["auth"] == (sid, token)
    outbound = db.query(Message).filter(Message.phone == "393336660006", Message.direction == "outbound").all()
    assert len(outbound) == 1
    assert token not in caplog.text
    get_settings.cache_clear()


def test_twilio_webhook_rest_delivery_is_idempotent(client, db, monkeypatch):
    token = "twilio-secret"
    monkeypatch.setenv("WHATSAPP_MODE", "twilio_sandbox")
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "ACtestsid")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", token)
    get_settings.cache_clear()

    calls: list[dict] = []
    _install_fake_twilio_client(monkeypatch, calls)

    params = {"From": "whatsapp:+393338880008", "Body": "ciao", "MessageSid": "SMRESTDUP"}
    url = "http://testserver/webhook/twilio"
    signature = _sign(token, url, params)
    headers = {"X-Twilio-Signature": signature}
    first = client.post("/webhook/twilio", data=params, headers=headers)
    second = client.post("/webhook/twilio", data=params, headers=headers)
    assert first.status_code == 200
    assert second.status_code == 200
    assert first.text == '<?xml version="1.0" encoding="UTF-8"?><Response></Response>'
    assert second.text == '<?xml version="1.0" encoding="UTF-8"?><Response></Response>'
    assert len(calls) == 1
    inbound = db.query(Message).filter(Message.phone == "393338880008", Message.direction == "inbound").all()
    assert len(inbound) == 1
    get_settings.cache_clear()


def test_twilio_webhook_logs_rest_send_errors(client, monkeypatch, caplog):
    token = "twilio-secret"
    monkeypatch.setenv("WHATSAPP_MODE", "twilio_sandbox")
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "ACtestsid")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", token)
    get_settings.cache_clear()

    calls: list[dict] = []
    _install_fake_twilio_client(monkeypatch, calls, status_code=500)

    params = {"From": "whatsapp:+393339990009", "Body": "ciao", "MessageSid": "SMRESTERR"}
    url = "http://testserver/webhook/twilio"
    signature = _sign(token, url, params)
    with caplog.at_level("ERROR"):
        response = client.post("/webhook/twilio", data=params, headers={"X-Twilio-Signature": signature})

    assert response.status_code == 200
    assert response.text == '<?xml version="1.0" encoding="UTF-8"?><Response></Response>'
    assert "Errore di invio REST Twilio" in caplog.text
    assert token not in caplog.text
    assert "393339990009" not in caplog.text
    get_settings.cache_clear()


def test_twilio_numeric_reply_advances_booking_flow(client, db, monkeypatch):
    monkeypatch.setenv("WHATSAPP_MODE", "twilio_sandbox")
    get_settings.cache_clear()
    client.post(
        "/webhook/twilio",
        data={"From": "whatsapp:+393332220002", "Body": "ciao", "MessageSid": "SMTEST2"},
    )
    response = client.post(
        "/webhook/twilio",
        data={"From": "whatsapp:+393332220002", "Body": "1", "MessageSid": "SMTEST3"},
    )
    assert response.status_code == 200
    assert "Quale trattamento vuoi prenotare?" in response.text
    assert "1. Plantare" in response.text
    conversation = db.get(Conversation, "393332220002")
    assert conversation.state == "booking_service"


def test_twilio_webhook_is_idempotent(client, db, monkeypatch):
    monkeypatch.setenv("WHATSAPP_MODE", "twilio_sandbox")
    get_settings.cache_clear()
    payload = {"From": "whatsapp:+393333330003", "Body": "ciao", "MessageSid": "SMDUP"}
    first = client.post("/webhook/twilio", data=payload)
    second = client.post("/webhook/twilio", data=payload)
    assert first.status_code == 200
    assert second.status_code == 200
    inbound = db.query(Message).filter(Message.phone == "393333330003", Message.direction == "inbound").all()
    assert len(inbound) == 1


def test_twilio_rejects_bad_signature_when_token_configured(client, monkeypatch):
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "twilio-secret")
    get_settings.cache_clear()
    response = client.post(
        "/webhook/twilio",
        data={"From": "whatsapp:+393331110001", "Body": "ciao"},
        headers={"X-Twilio-Signature": "invalid"},
    )
    assert response.status_code == 403
    get_settings.cache_clear()


def test_twilio_accepts_valid_signature(client, monkeypatch):
    token = "twilio-secret"
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", token)
    get_settings.cache_clear()
    params = {"From": "whatsapp:+393334440004", "Body": "ciao", "MessageSid": "SMSIG"}
    url = "http://testserver/webhook/twilio"
    signature = _sign(token, url, params)
    response = client.post("/webhook/twilio", data=params, headers={"X-Twilio-Signature": signature})
    assert response.status_code == 200
    assert "<Message>" in response.text
    get_settings.cache_clear()


def test_twilio_signature_helper():
    token = "abc"
    url = "https://example.com/webhook/twilio"
    params = {"Body": "ciao", "From": "whatsapp:+39123"}
    good = _sign(token, url, params)
    assert verify_twilio_signature(token, url, params, good) is True
    assert verify_twilio_signature(token, url, params, "nope") is False
    assert verify_twilio_signature("", url, params, None) is True


def test_twilio_handover_pauses_bot(client, db, monkeypatch):
    monkeypatch.setenv("WHATSAPP_MODE", "twilio_sandbox")
    get_settings.cache_clear()
    client.post("/webhook/twilio", data={"From": "whatsapp:+393335550005", "Body": "ciao", "MessageSid": "SMH1"})
    paused = client.post(
        "/webhook/twilio",
        data={"From": "whatsapp:+393335550005", "Body": "5", "MessageSid": "SMH2"},
    )
    assert "operatrice" in paused.text.lower()
    silent = client.post(
        "/webhook/twilio",
        data={"From": "whatsapp:+393335550005", "Body": "Ho una domanda", "MessageSid": "SMH3"},
    )
    assert "<Message>" not in silent.text
    conversation = db.get(Conversation, "393335550005")
    assert conversation.handover_active is True
    assert db.query(Appointment).count() == 0
