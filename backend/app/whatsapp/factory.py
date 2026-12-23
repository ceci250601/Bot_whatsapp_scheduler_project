from app.config import Settings, get_settings
from app.whatsapp.base import WhatsAppTransport
from app.whatsapp.cloud import CloudApiTransport
from app.whatsapp.demo import DemoTransport
from app.whatsapp.twilio import TwilioTransport


def get_transport(settings: Settings | None = None) -> WhatsAppTransport:
    settings = settings or get_settings()
    if settings.is_cloud_api:
        return CloudApiTransport(settings)
    if settings.is_twilio_sandbox:
        return TwilioTransport(settings)
    return DemoTransport()
