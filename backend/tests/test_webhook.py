import hashlib
import hmac
import json

from app.config import get_settings
from app.models import Message
from app.security import verify_meta_signature


def test_webhook_verification_success(client):
    response = client.get(
        "/webhook",
        params={"hub.mode": "subscribe", "hub.verify_token": "test-verify-token", "hub.challenge": "12345"},
    )
    assert response.status_code == 200
    assert response.text == "12345"


def test_webhook_verification_rejects_wrong_token(client):
    response = client.get(
        "/webhook",
        params={"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "12345"},
    )
    assert response.status_code == 403


def test_signature_helper_accepts_valid_hmac():
    secret = "app-secret"
    body = b'{"ok":true}'
    digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    assert verify_meta_signature(secret, body, f"sha256={digest}") is True
    assert verify_meta_signature(secret, body, "sha256=deadbeef") is False
    assert verify_meta_signature("", body, None) is True


def test_webhook_post_handles_text_and_is_idempotent(client, db, monkeypatch):
    payload = {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "WABA",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "contacts": [{"profile": {"name": "Marta"}, "wa_id": "393331234567"}],
                            "messages": [
                                {
                                    "from": "393331234567",
                                    "id": "wamid.TEST1",
                                    "timestamp": "1749416383",
                                    "type": "text",
                                    "text": {"body": "ciao"},
                                }
                            ],
                        },
                    }
                ],
            }
        ],
    }
    first = client.post("/webhook", json=payload)
    second = client.post("/webhook", json=payload)
    assert first.status_code == 200
    assert second.status_code == 200
    inbound = db.query(Message).filter(Message.phone == "393331234567", Message.direction == "inbound").all()
    outbound = db.query(Message).filter(Message.phone == "393331234567", Message.direction == "outbound").all()
    assert len(inbound) == 1
    assert len(outbound) >= 1


def test_webhook_rejects_bad_signature_when_secret_configured(client, monkeypatch):
    monkeypatch.setenv("META_APP_SECRET", "super-secret")
    get_settings.cache_clear()
    # Il router legge get_settings() a ogni richiesta
    body = {"object": "whatsapp_business_account", "entry": []}
    raw = json.dumps(body).encode()
    response = client.post("/webhook", content=raw, headers={"Content-Type": "application/json", "X-Hub-Signature-256": "sha256=00"})
    assert response.status_code == 403
    get_settings.cache_clear()


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
