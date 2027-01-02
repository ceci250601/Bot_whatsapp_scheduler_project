import json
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

    def _from_address(self) -> str:
        from_addr = self.settings.twilio_whatsapp_from or "whatsapp:+14155238886"
        if not from_addr.startswith("whatsapp:"):
            from_addr = f"whatsapp:{from_addr}"
        return from_addr

    def _credentials_ready(self) -> bool:
        return bool(self.settings.twilio_account_sid and self.settings.twilio_auth_token)

    def _with_status_callback(self, data: dict) -> dict:
        from app.twilio_delivery import status_callback_url

        callback = status_callback_url()
        if callback:
            data = {**data, "StatusCallback": callback}
        return data

    def _post_message(self, data: dict) -> dict:
        url = (
            f"https://api.twilio.com/2010-04-01/Accounts/"
            f"{self.settings.twilio_account_sid}/Messages.json"
        )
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

    def send(self, phone: str, message: OutgoingMessage) -> dict:
        if not self._credentials_ready():
            logger.info("Twilio REST non configurato: il messaggio resta solo in TwiML/database")
            return {"mode": "twilio_sandbox", "skipped": True, "to": phone}

        data = self._with_status_callback(
            {
                "From": self._from_address(),
                "To": twilio_whatsapp_address(phone),
                "Body": message.as_plain_text(),
            }
        )
        return self._post_message(data)

    def send_content(
        self,
        phone: str,
        *,
        content_sid: str,
        content_variables: dict[str, str] | None = None,
    ) -> dict:
        if not self._credentials_ready():
            logger.info("Twilio REST non configurato: il template resta solo in TwiML/database")
            return {"mode": "twilio_sandbox", "skipped": True, "to": phone}

        sid = (content_sid or "").strip()
        if not sid:
            raise RuntimeError("TWILIO_REMINDER_CONTENT_SID è obbligatorio per inviare il template Twilio")

        data = {
            "From": self._from_address(),
            "To": twilio_whatsapp_address(phone),
            "ContentSid": sid,
        }
        if content_variables:
            data["ContentVariables"] = json.dumps(content_variables, ensure_ascii=False)
        data = self._with_status_callback(data)
        logger.info("Invio template Twilio ContentSid=%s", sid)
        return self._post_message(data)
