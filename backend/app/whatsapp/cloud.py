import logging

import httpx

from app.config import Settings
from app.whatsapp.base import WhatsAppTransport
from app.whatsapp.types import OutgoingMessage

logger = logging.getLogger(__name__)


class CloudApiTransport(WhatsAppTransport):
    mode = "cloud_api"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def send(self, phone: str, message: OutgoingMessage) -> dict:
        if not self.settings.meta_access_token or not self.settings.meta_phone_number_id:
            raise RuntimeError("META_ACCESS_TOKEN e META_PHONE_NUMBER_ID sono obbligatori in modalità cloud_api")

        url = (
            f"https://graph.facebook.com/{self.settings.graph_api_version}/"
            f"{self.settings.meta_phone_number_id}/messages"
        )
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": phone,
            **message.to_payload(),
        }
        headers = {
            "Authorization": f"Bearer {self.settings.meta_access_token}",
            "Content-Type": "application/json",
        }
        with httpx.Client(timeout=20.0) as client:
            response = client.post(url, json=payload, headers=headers)
        if response.status_code >= 400:
            logger.error("Invio WhatsApp fallito (%s): %s", response.status_code, response.text)
            response.raise_for_status()
        return response.json()

    def send_template(
        self,
        phone: str,
        *,
        name: str,
        language: str,
        body_parameters: list[str],
    ) -> dict:
        if not self.settings.meta_access_token or not self.settings.meta_phone_number_id:
            raise RuntimeError("META_ACCESS_TOKEN e META_PHONE_NUMBER_ID sono obbligatori in modalità cloud_api")

        url = (
            f"https://graph.facebook.com/{self.settings.graph_api_version}/"
            f"{self.settings.meta_phone_number_id}/messages"
        )
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": phone,
            "type": "template",
            "template": {
                "name": name,
                "language": {"code": language or "it"},
                "components": [
                    {
                        "type": "body",
                        "parameters": [{"type": "text", "text": value} for value in body_parameters],
                    }
                ],
            },
        }
        headers = {
            "Authorization": f"Bearer {self.settings.meta_access_token}",
            "Content-Type": "application/json",
        }
        with httpx.Client(timeout=20.0) as client:
            response = client.post(url, json=payload, headers=headers)
        if response.status_code >= 400:
            logger.error("Invio template WhatsApp fallito (%s): %s", response.status_code, response.text)
            response.raise_for_status()
        return response.json()
