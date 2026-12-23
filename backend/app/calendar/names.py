"""Lettura al volo dei nomi cliente da Google Calendar, senza persistenza."""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta

from app.calendar.factory import get_calendar_client
from app.calendar.types import CalendarError, CalendarEvent
from app.config import get_settings
from app.models import Appointment
from app.privacy import privacy_enabled
from app.timeutils import ensure_aware

logger = logging.getLogger(__name__)

_CLIENT_LINE = re.compile(r"^Cliente:\s*(.+)$", re.IGNORECASE | re.MULTILINE)


def calendar_dashboard_names_enabled() -> bool:
    settings = get_settings()
    return bool(privacy_enabled() and settings.google_calendar_enabled)


def client_name_from_event(event: CalendarEvent) -> str:
    match = _CLIENT_LINE.search(event.description or "")
    if match:
        name = match.group(1).strip()
        if name:
            return name
    summary = (event.summary or "").strip()
    if " — " in summary:
        name = summary.split(" — ", 1)[1].strip()
        if name:
            return name
    return ""


def _range_for_appointments(appointments: list[Appointment]) -> tuple[datetime, datetime] | None:
    starts = [ensure_aware(item.start_at) for item in appointments if item.google_event_id]
    ends = [ensure_aware(item.end_at) for item in appointments if item.google_event_id]
    if not starts or not ends:
        return None
    return min(starts) - timedelta(days=1), max(ends) + timedelta(days=1)


def live_names_by_event_id(
    appointments: list[Appointment],
    *,
    range_start: datetime | None = None,
    range_end: datetime | None = None,
) -> dict[str, str]:
    """Una sola lettura Calendar per l'intervallo; in caso di errore torna una mappa vuota."""
    if not calendar_dashboard_names_enabled():
        return {}
    calendar = get_calendar_client()
    if calendar is None:
        return {}
    event_ids = {item.google_event_id for item in appointments if item.google_event_id}
    if not event_ids:
        return {}
    if range_start is None or range_end is None:
        bounds = _range_for_appointments(appointments)
        if bounds is None:
            return {}
        range_start, range_end = bounds
    try:
        events = calendar.list_events(range_start, range_end)
    except CalendarError:
        logger.warning("Google Calendar non disponibile per i nomi in dashboard")
        return {}
    except Exception:  # noqa: BLE001
        logger.warning("Lettura nomi da Google Calendar non riuscita")
        return {}
    names: dict[str, str] = {}
    for event in events:
        if event.event_id not in event_ids:
            continue
        name = client_name_from_event(event)
        if name:
            names[event.event_id] = name
    return names


def live_name_for_appointment(appointment: Appointment, names_by_event: dict[str, str]) -> str:
    if not appointment.google_event_id:
        return ""
    return names_by_event.get(appointment.google_event_id, "")
