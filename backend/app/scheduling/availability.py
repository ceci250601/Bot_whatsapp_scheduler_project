"""Disponibilità per la dashboard: orari liberi al minuto e occupazione del giorno."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from sqlalchemy.orm import Session, joinedload

from app.calendar import CalendarError, get_calendar_client
from app.calendar.names import live_name_for_appointment, live_names_by_event_id
from app.models import Appointment, Service, WorkingHour
from app.privacy import privacy_enabled
from app.timeutils import combine_local, ensure_aware, format_time, now_local, tz


def overlaps(start_a: datetime, end_a: datetime, start_b: datetime, end_b: datetime) -> bool:
    return start_a < end_b and start_b < end_a


def as_local(value: datetime) -> datetime:
    """Interpreta un datetime naive come ora locale dello studio."""
    if value.tzinfo is None:
        return value.replace(tzinfo=tz())
    return ensure_aware(value)


@dataclass
class OccupiedInterval:
    start: datetime
    end: datetime
    label: str
    kind: str
    appointment_id: int | None = None
    client_label: str = ""
    service_name: str = ""


@dataclass
class FreeInterval:
    start: datetime
    end: datetime
    fits_duration: bool


@dataclass
class TimeCheck:
    start_at: datetime
    end_at: datetime
    available: bool
    outside_hours: bool
    in_past: bool
    message: str
    warnings: list[str] = field(default_factory=list)
    conflicts: list[OccupiedInterval] = field(default_factory=list)


def _appointment_client_label(appointment: Appointment, live_name: str) -> str:
    display = appointment.display_code or appointment.client_name or "Cliente"
    if privacy_enabled():
        return live_name or display
    return appointment.client_name or display


def _appointment_service_name(appointment: Appointment) -> str:
    if appointment.service is not None:
        return appointment.service.name
    return appointment.service_name or "Servizio"


def _calendar_events_for_day(day: date) -> list:
    calendar = get_calendar_client()
    if calendar is None:
        return []
    day_start = combine_local(day, datetime.min.time())
    return calendar.list_events(day_start, day_start + timedelta(days=1))


def occupied_intervals(
    db: Session,
    day: date,
    *,
    exclude_appointment_id: int | None = None,
) -> list[OccupiedInterval]:
    day_start = combine_local(day, datetime.min.time())
    day_end = day_start + timedelta(days=1)
    appointments = (
        db.query(Appointment)
        .options(joinedload(Appointment.service))
        .filter(
            Appointment.status == "confirmed",
            Appointment.start_at < day_end,
            Appointment.end_at > day_start,
        )
        .order_by(Appointment.start_at)
        .all()
    )
    excluded_event_ids: set[str] = set()
    if exclude_appointment_id is not None:
        excluded = next((item for item in appointments if item.id == exclude_appointment_id), None)
        if excluded is not None and excluded.google_event_id:
            excluded_event_ids.add(excluded.google_event_id)
        appointments = [item for item in appointments if item.id != exclude_appointment_id]

    live_names = live_names_by_event_id(appointments, range_start=day_start, range_end=day_end)
    occupied: list[OccupiedInterval] = []
    linked_event_ids: set[str] = set(excluded_event_ids)
    for appointment in appointments:
        start = ensure_aware(appointment.start_at)
        end = ensure_aware(appointment.end_at)
        client = _appointment_client_label(appointment, live_name_for_appointment(appointment, live_names))
        service_name = _appointment_service_name(appointment)
        occupied.append(
            OccupiedInterval(
                start=start,
                end=end,
                label=f"{client} {format_time(start)}–{format_time(end)} ({service_name})",
                kind="appointment",
                appointment_id=appointment.id,
                client_label=client,
                service_name=service_name,
            )
        )
        if appointment.google_event_id:
            linked_event_ids.add(appointment.google_event_id)

    try:
        events = _calendar_events_for_day(day)
    except CalendarError:
        raise
    for event in events:
        if event.event_id and event.event_id in linked_event_ids:
            continue
        start = ensure_aware(event.start)
        end = ensure_aware(event.end)
        if not overlaps(start, end, day_start, day_end):
            continue
        summary = (event.summary or "").strip()
        if privacy_enabled() or not summary:
            title = "Impegno sul calendario"
        else:
            title = summary
        occupied.append(
            OccupiedInterval(
                start=start,
                end=end,
                label=f"{title} {format_time(start)}–{format_time(end)}",
                kind="calendar",
            )
        )

    occupied.sort(key=lambda item: (item.start, item.end, item.label))
    return occupied


def _merge_busy(intervals: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    if not intervals:
        return []
    ordered = sorted(intervals, key=lambda item: item[0])
    merged = [ordered[0]]
    for start, end in ordered[1:]:
        last_start, last_end = merged[-1]
        if start <= last_end:
            merged[-1] = (last_start, max(last_end, end))
        else:
            merged.append((start, end))
    return merged


def working_windows(db: Session, day: date) -> list[tuple[datetime, datetime]]:
    hours = (
        db.query(WorkingHour)
        .filter(WorkingHour.weekday == day.weekday())
        .order_by(WorkingHour.start_time)
        .all()
    )
    return [(combine_local(day, item.start_time), combine_local(day, item.end_time)) for item in hours]


def free_intervals(
    db: Session,
    day: date,
    occupied: list[OccupiedInterval],
    *,
    duration_minutes: int,
) -> list[FreeInterval]:
    duration = timedelta(minutes=duration_minutes)
    busy = _merge_busy([(item.start, item.end) for item in occupied])
    free: list[FreeInterval] = []
    for window_start, window_end in working_windows(db, day):
        cursor = window_start
        for busy_start, busy_end in busy:
            if busy_end <= window_start or busy_start >= window_end:
                continue
            gap_end = min(max(busy_start, window_start), window_end)
            if cursor < gap_end:
                free.append(
                    FreeInterval(
                        start=cursor,
                        end=gap_end,
                        fits_duration=(gap_end - cursor) >= duration,
                    )
                )
            cursor = max(cursor, min(busy_end, window_end))
        if cursor < window_end:
            free.append(
                FreeInterval(
                    start=cursor,
                    end=window_end,
                    fits_duration=(window_end - cursor) >= duration,
                )
            )
    return free


def interval_within_working_hours(db: Session, start_at: datetime, end_at: datetime) -> bool:
    start_at = ensure_aware(start_at)
    end_at = ensure_aware(end_at)
    for window_start, window_end in working_windows(db, start_at.date()):
        if window_start <= start_at and end_at <= window_end:
            return True
    return False


def overlapping_occupied(
    occupied: list[OccupiedInterval],
    start_at: datetime,
    end_at: datetime,
) -> list[OccupiedInterval]:
    start_at = ensure_aware(start_at)
    end_at = ensure_aware(end_at)
    return [item for item in occupied if overlaps(start_at, end_at, item.start, item.end)]


def conflict_message(conflicts: list[OccupiedInterval]) -> str:
    if not conflicts:
        return "Occupato: questo orario non è disponibile."
    details = "; ".join(item.label for item in conflicts)
    return f"Occupato: si sovrappone a {details}"


def check_staff_time(
    db: Session,
    service: Service,
    start_at: datetime,
    *,
    now: datetime | None = None,
    exclude_appointment_id: int | None = None,
) -> TimeCheck:
    start_at = as_local(start_at)
    now = ensure_aware(now or now_local())
    end_at = start_at + timedelta(minutes=service.duration_minutes)
    occupied = occupied_intervals(db, start_at.date(), exclude_appointment_id=exclude_appointment_id)
    conflicts = overlapping_occupied(occupied, start_at, end_at)
    in_past = start_at < now
    outside_hours = not interval_within_working_hours(db, start_at, end_at)
    warnings: list[str] = []
    if outside_hours:
        warnings.append(
            f"Attenzione: {format_time(start_at)}–{format_time(end_at)} è fuori dagli orari di apertura dello studio."
        )
    if in_past:
        message = "Questo orario è già passato."
        available = False
    elif conflicts:
        message = conflict_message(conflicts)
        available = False
    else:
        message = f"Libero: {format_time(start_at)}–{format_time(end_at)}"
        available = True
    return TimeCheck(
        start_at=start_at,
        end_at=end_at,
        available=available,
        outside_hours=outside_hours,
        in_past=in_past,
        message=message,
        warnings=warnings,
        conflicts=conflicts,
    )


def day_availability(
    db: Session,
    service: Service,
    day: date,
    *,
    start_at: datetime | None = None,
    now: datetime | None = None,
    exclude_appointment_id: int | None = None,
) -> dict:
    occupied = occupied_intervals(db, day, exclude_appointment_id=exclude_appointment_id)
    free = free_intervals(db, day, occupied, duration_minutes=service.duration_minutes)
    payload = {
        "day": day,
        "service_id": service.id,
        "duration_minutes": service.duration_minutes,
        "working_hours": [
            {"start": format_time(start), "end": format_time(end)}
            for start, end in working_windows(db, day)
        ],
        "occupied": occupied,
        "free": free,
        "check": None,
    }
    if start_at is not None:
        local_start = as_local(start_at)
        if local_start.date() != day:
            raise ValueError("L'orario selezionato non appartiene al giorno indicato.")
        payload["check"] = check_staff_time(
            db,
            service,
            local_start,
            now=now,
            exclude_appointment_id=exclude_appointment_id,
        )
    return payload


def staff_start_is_available(
    db: Session,
    service: Service,
    start_at: datetime,
    *,
    now: datetime | None = None,
    exclude_appointment_id: int | None = None,
) -> TimeCheck:
    return check_staff_time(
        db,
        service,
        start_at,
        now=now,
        exclude_appointment_id=exclude_appointment_id,
    )
