import logging

import httpx

from app.config import Settings
from app.phones import normalize_phone
from app.whatsapp.base import WhatsAppTransport
from app.whatsapp.types import OutgoingMessage

logger = logging.getLogger(__name__)


def twilio_whatsapp_address(phone: str) -> str:
    digits = normalize_phone(phone)
    return f"whatsapp:+{digits}"


class TwilioTransport(WhatsAppTransport):
    """Invio asincrono via API REST Twilio (handover, ripresa bot, messaggi operatrice)."""

    mode = "twilio_sandbox"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def send(self, phone: str, message: OutgoingMessage) -> dict:
        if not self.settings.twilio_account_sid or not self.settings.twilio_auth_token:
            logger.info("Twilio REST non configurato: il messaggio resta solo in TwiML/database")
            return {"mode": "twilio_sandbox", "skipped": True, "to": phone}

        url = (
            f"https://api.twilio.com/2010-04-01/Accounts/"
            f"{self.settings.twilio_account_sid}/Messages.json"
        )
        from_addr = self.settings.twilio_whatsapp_from or "whatsapp:+14155238886"
        if not from_addr.startswith("whatsapp:"):
            from_addr = f"whatsapp:{from_addr}"
        data = {
            "From": from_addr,
            "To": twilio_whatsapp_address(phone),
            "Body": message.as_plain_text(),
        }
        with httpx.Client(timeout=20.0) as client:
            response = client.post(
                url,
                data=data,
                auth=(self.settings.twilio_account_sid, self.settings.twilio_auth_token),
            )
        if response.status_code >= 400:
            logger.error("Invio Twilio fallito (%s): %s", response.status_code, response.text)
            response.raise_for_status()
        return response.json()
