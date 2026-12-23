from datetime import date, datetime, timedelta

from sqlalchemy.orm import Session

from app.calendar import get_calendar_client
from app.config import get_settings
from app.models import Appointment, Service, WorkingHour
from app.privacy import storage_key
from app.timeutils import combine_local, ensure_aware, now_local


def _aware(value: datetime) -> datetime:
    return ensure_aware(value)


def _overlaps(start_a: datetime, end_a: datetime, start_b: datetime, end_b: datetime) -> bool:
    return start_a < end_b and start_b < end_a


def confirmed_appointments_on_day(
    db: Session,
    day: date,
    *,
    exclude_appointment_id: int | None = None,
) -> list[Appointment]:
    start = combine_local(day, datetime.min.time())
    end = start + timedelta(days=1)
    query = db.query(Appointment).filter(
        Appointment.status == "confirmed",
        Appointment.start_at < end,
        Appointment.end_at > start,
    )
    if exclude_appointment_id is not None:
        query = query.filter(Appointment.id != exclude_appointment_id)
    return query.all()


def available_slots(
    db: Session,
    service: Service,
    day: date,
    *,
    now: datetime | None = None,
    exclude_appointment_id: int | None = None,
) -> list[datetime]:
    settings = get_settings()
    now = _aware(now or now_local())
    min_start = now + timedelta(minutes=settings.min_notice_minutes)
    duration = timedelta(minutes=service.duration_minutes)
    step = timedelta(minutes=settings.slot_step_minutes)

    hours = (
        db.query(WorkingHour)
        .filter(WorkingHour.weekday == day.weekday())
        .order_by(WorkingHour.start_time)
        .all()
    )
    busy = confirmed_appointments_on_day(db, day, exclude_appointment_id=exclude_appointment_id)
    calendar_busy = []
    calendar = get_calendar_client()
    if calendar is not None:
        day_start = combine_local(day, datetime.min.time())
        calendar_busy = calendar.busy_intervals(day_start, day_start + timedelta(days=1))
        if exclude_appointment_id is not None:
            excluded = db.get(Appointment, exclude_appointment_id)
            if excluded and excluded.google_event_id:
                calendar_busy = [item for item in calendar_busy if item.event_id != excluded.google_event_id]
    slots: list[datetime] = []

    for interval in hours:
        cursor = combine_local(day, interval.start_time)
        interval_end = combine_local(day, interval.end_time)
        while cursor + duration <= interval_end:
            slot_end = cursor + duration
            if cursor >= min_start:
                conflict = any(
                    _overlaps(cursor, slot_end, _aware(item.start_at), _aware(item.end_at)) for item in busy
                ) or any(
                    _overlaps(cursor, slot_end, _aware(item.start), _aware(item.end)) for item in calendar_busy
                )
                if not conflict:
                    slots.append(cursor)
            cursor += step
    return slots


def available_days(
    db: Session,
    service: Service,
    *,
    now: datetime | None = None,
    exclude_appointment_id: int | None = None,
    limit: int | None = None,
) -> list[date]:
    settings = get_settings()
    now = _aware(now or now_local())
    horizon = settings.booking_horizon_days
    days: list[date] = []
    for offset in range(horizon + 1):
        day = (now + timedelta(days=offset)).date()
        if available_slots(db, service, day, now=now, exclude_appointment_id=exclude_appointment_id):
            days.append(day)
            if limit is not None and len(days) >= limit:
                break
    return days


def list_upcoming_appointments(db: Session, phone: str, *, now: datetime | None = None) -> list[Appointment]:
    now = _aware(now or now_local())
    key = phone
    try:
        key = storage_key(phone)
    except Exception:  # noqa: BLE001
        key = phone
    rows = (
        db.query(Appointment)
        .filter(
            Appointment.phone == key,
            Appointment.status == "confirmed",
            Appointment.end_at >= now,
        )
        .order_by(Appointment.start_at)
        .all()
    )
    return rows


def slot_is_available(
    db: Session,
    service: Service,
    start_at: datetime,
    *,
    now: datetime | None = None,
    exclude_appointment_id: int | None = None,
) -> bool:
    start_at = ensure_aware(start_at)
    slots = available_slots(
        db,
        service,
        start_at.date(),
        now=now,
        exclude_appointment_id=exclude_appointment_id,
    )
    return any(slot == start_at for slot in slots)
