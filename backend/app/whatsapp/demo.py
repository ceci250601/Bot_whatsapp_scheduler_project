from app.whatsapp.base import WhatsAppTransport
from app.whatsapp.types import OutgoingMessage


class DemoTransport(WhatsAppTransport):
    """Non chiama Meta: il messaggio è già persistito dal motore conversazionale."""

    mode = "demo"

    def send(self, phone: str, message: OutgoingMessage) -> dict:
        return {
            "messaging_product": "whatsapp",
            "mode": "demo",
            "to": phone,
            "messages": [{"id": f"demo-{phone}"}],
            "preview": message.as_demo_dict(),
        }
