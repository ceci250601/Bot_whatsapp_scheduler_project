from abc import ABC, abstractmethod

from app.whatsapp.types import OutgoingMessage


class WhatsAppTransport(ABC):
    mode: str

    @abstractmethod
    def send(self, phone: str, message: OutgoingMessage) -> dict:
        raise NotImplementedError
