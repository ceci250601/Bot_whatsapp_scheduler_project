from datetime import datetime
from uuid import uuid4

from app.calendar.types import BusyInterval, CalendarError, CalendarEvent
from app.timeutils import ensure_aware


class MemoryCalendarClient:
    """Adapter in memoria per test offline e demo senza credenziali Google."""

    def __init__(self) -> None:
        self.events: dict[str, dict] = {}
        self.fail_next = False

    def _maybe_fail(self) -> None:
        if self.fail_next:
            self.fail_next = False
            raise CalendarError("Google Calendar non raggiungibile (mock).")

    def list_events(self, start: datetime, end: datetime) -> list[CalendarEvent]:
        self._maybe_fail()
        start = ensure_aware(start)
        end = ensure_aware(end)
        found: list[CalendarEvent] = []
        for event_id, event in self.events.items():
            if event.get("status") == "cancelled":
                continue
            ev_start = ensure_aware(event["start"])
            ev_end = ensure_aware(event["end"])
            if ev_start < end and start < ev_end:
                found.append(
                    CalendarEvent(
                        event_id=event_id,
                        summary=str(event.get("summary") or ""),
                        description=str(event.get("description") or ""),
                        start=ev_start,
                        end=ev_end,
                        status=str(event.get("status") or "confirmed"),
                    )
                )
        found.sort(key=lambda item: item.start)
        return found

    def busy_intervals(self, start: datetime, end: datetime) -> list[BusyInterval]:
        return [
            BusyInterval(start=item.start, end=item.end, event_id=item.event_id)
            for item in self.list_events(start, end)
        ]

    def create_event(
        self,
        *,
        summary: str,
        description: str,
        start: datetime,
        end: datetime,
        phone: str = "",
    ) -> str:
        self._maybe_fail()
        event_id = f"gcal-{uuid4().hex[:12]}"
        self.events[event_id] = {
            "summary": summary,
            "description": description,
            "start": ensure_aware(start),
            "end": ensure_aware(end),
            "status": "confirmed",
            "client_phone": phone or "",
            "extendedProperties": {"private": {"client_phone": phone}} if phone else {},
        }
        return event_id

    def get_event(self, event_id: str) -> dict:
        self._maybe_fail()
        event = self.events.get(event_id)
        if event is None or event.get("status") == "cancelled":
            raise CalendarError("Evento Google Calendar non trovato.")
        return event

    def update_event(
        self,
        event_id: str,
        *,
        start: datetime,
        end: datetime,
        summary: str | None = None,
        description: str | None = None,
        phone: str | None = None,
    ) -> None:
        self._maybe_fail()
        event = self.events.get(event_id)
        if event is None or event.get("status") == "cancelled":
            raise CalendarError("Evento Google Calendar non trovato.")
        event["start"] = ensure_aware(start)
        event["end"] = ensure_aware(end)
        if summary:
            event["summary"] = summary
        if description is not None:
            event["description"] = description
        if phone is not None:
            event["client_phone"] = phone
            event["extendedProperties"] = {"private": {"client_phone": phone}} if phone else {}

    def delete_event(self, event_id: str) -> None:
        self._maybe_fail()
        event = self.events.get(event_id)
        if event is None:
            return
        event["status"] = "cancelled"

    def add_manual_block(self, start: datetime, end: datetime, summary: str = "Impegno studio") -> str:
        return self.create_event(summary=summary, description=summary, start=start, end=end)
