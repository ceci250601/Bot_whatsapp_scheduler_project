from app.calendar.google import GoogleCalendarClient
from app.calendar.memory import MemoryCalendarClient
from app.config import Settings, get_settings

_MEMORY = MemoryCalendarClient()
_CLIENT = None


def get_calendar_client(settings: Settings | None = None):
    global _CLIENT
    settings = settings or get_settings()
    if not settings.google_calendar_enabled:
        return None
    adapter = (settings.google_calendar_adapter or "google").strip().lower()
    if adapter == "memory":
        return _MEMORY
    if _CLIENT is None:
        _CLIENT = GoogleCalendarClient(settings)
    return _CLIENT


def reset_calendar_client() -> None:
    global _CLIENT, _MEMORY
    _CLIENT = None
    _MEMORY = MemoryCalendarClient()


def memory_calendar() -> MemoryCalendarClient:
    return _MEMORY
