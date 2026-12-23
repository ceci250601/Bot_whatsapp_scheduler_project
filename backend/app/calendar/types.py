from dataclasses import dataclass
from datetime import datetime


class CalendarError(Exception):
    def __init__(self, message: str = "Non riesco a leggere o aggiornare Google Calendar in questo momento.") -> None:
        super().__init__(message)
        self.message = message


@dataclass
class BusyInterval:
    start: datetime
    end: datetime
    event_id: str = ""


@dataclass
class CalendarEvent:
    event_id: str
    summary: str
    description: str
    start: datetime
    end: datetime
    status: str = "confirmed"
