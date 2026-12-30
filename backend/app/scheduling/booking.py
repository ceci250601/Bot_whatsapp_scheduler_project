from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.calendar import CalendarError, get_calendar_client
from app.config import get_settings
from app.models import Appointment, Service
from app.phones import normalize_phone
from app.privacy import (
    display_code_for_hash,
    hash_phone,
    privacy_enabled,
    public_client_name,
    remember_session,
    session_for,
    storage_key,
)
from app.scheduling.availability import as_local, staff_start_is_available
from app.scheduling.slots import slot_is_available
from app.timeutils import ensure_aware, now_local


class BookingError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def _get_active_service(db: Session, service_id: int) -> Service:
    if service_id is None:
        raise BookingError("Il servizio selezionato non è disponibile.")
    service = db.get(Service, service_id)
    if service is None or not service.active:
        raise BookingError("Il servizio selezionato non è disponibile.")
    return service


def _resolve_phone(phone: str) -> str:
    raw = (phone or "").strip()
    session = session_for(raw)
    if session.phone:
        return session.phone
    try:
        return normalize_phone(raw)
    except ValueError as exc:
        raise BookingError("Numero di telefono non disponibile per questa prenotazione.") from exc


def _event_description(client_name: str, phone: str, service_name: str) -> str:
    lines = [f"Cliente: {client_name}", f"Servizio: {service_name}"]
    if phone:
        lines.append(f"Telefono: {phone}")
    return "\n".join(lines)


def create_appointment(
    db: Session,
    *,
    phone: str,
    client_name: str,
    service_id: int,
    start_at: datetime,
    notes: str = "",
    now: datetime | None = None,
    staff: bool = False,
) -> Appointment:
    real_phone = _resolve_phone(phone)
    remember_session(real_phone, client_name=client_name)
    client_name = (client_name or "").strip()
    if len(client_name) < 2:
        raise BookingError("Inserisci un nome valido.")

    service = _get_active_service(db, service_id)
    start_at = as_local(start_at) if staff else ensure_aware(start_at)
    now = now or now_local()

    try:
        if staff:
            check = staff_start_is_available(db, service, start_at, now=now)
            if not check.available:
                raise BookingError(check.message)
        else:
            available = slot_is_available(db, service, start_at, now=now)
            if not available:
                raise BookingError("Questo orario non è più disponibile. Scegli un altro slot.")
    except CalendarError as exc:
        raise BookingError(exc.message) from exc

    end_at = start_at + timedelta(minutes=service.duration_minutes)
    phone_digest = hash_phone(real_phone)
    key = storage_key(real_phone)
    display = display_code_for_hash(phone_digest)
    google_event_id = None
    calendar = get_calendar_client()
    if calendar is not None:
        try:
            google_event_id = calendar.create_event(
                summary=f"{service.name} — {client_name}",
                description=_event_description(client_name, real_phone, service.name),
                start=start_at,
                end=end_at,
                phone=real_phone,
            )
        except CalendarError as exc:
            raise BookingError(exc.message) from exc

    appointment = Appointment(
        phone=key,
        phone_hash=phone_digest,
        display_code=display,
        client_name=public_client_name(client_name, phone_digest),
        service_id=service.id,
        service_name=service.name,
        start_at=start_at,
        end_at=end_at,
        status="confirmed",
        notes="" if privacy_enabled() else (notes or ""),
        google_event_id=google_event_id,
    )
    db.add(appointment)
    try:
        db.commit()
    except Exception:
        db.rollback()
        if calendar is not None and google_event_id:
            try:
                calendar.delete_event(google_event_id)
            except CalendarError:
                pass
        raise
    db.refresh(appointment)
    from app.reminder_scheduler import schedule_reminder_for_appointment

    schedule_reminder_for_appointment(appointment, db=db, now=now)
    db.refresh(appointment)
    return appointment


def _appointment_matches_phone(appointment: Appointment, phone: str) -> bool:
    key = storage_key(phone) if not session_for(phone).phone else storage_key(session_for(phone).phone or phone)
    # phone può essere il numero reale, l'hash o la chiave già persistita
    candidates = {phone, key}
    try:
        candidates.add(storage_key(phone))
        candidates.add(hash_phone(phone))
    except Exception:  # noqa: BLE001
        pass
    session = session_for(phone)
    if session.phone:
        candidates.add(storage_key(session.phone))
        candidates.add(hash_phone(session.phone))
    return appointment.phone in candidates or appointment.phone_hash in candidates


def cancel_appointment(db: Session, appointment_id: int, *, phone: str | None = None) -> Appointment:
    appointment = db.get(Appointment, appointment_id)
    if appointment is None:
        raise BookingError("Appuntamento non trovato.")
    if phone is not None and not _appointment_matches_phone(appointment, phone):
        raise BookingError("Questo appuntamento non appartiene a questo numero.")
    if appointment.status == "cancelled":
        raise BookingError("L'appuntamento è già stato annullato.")
    calendar = get_calendar_client()
    if calendar is not None and appointment.google_event_id:
        try:
            calendar.delete_event(appointment.google_event_id)
        except CalendarError as exc:
            raise BookingError(exc.message) from exc
    appointment.status = "cancelled"
    db.commit()
    db.refresh(appointment)
    from app.reminder_scheduler import cancel_reminder_job

    cancel_reminder_job(appointment.id)
    return appointment


def reschedule_appointment(
    db: Session,
    appointment_id: int,
    new_start: datetime,
    *,
    phone: str | None = None,
    now: datetime | None = None,
) -> Appointment:
    appointment = db.get(Appointment, appointment_id)
    if appointment is None or appointment.status != "confirmed":
        raise BookingError("Appuntamento non trovato o già annullato.")
    if phone is not None and not _appointment_matches_phone(appointment, phone):
        raise BookingError("Questo appuntamento non appartiene a questo numero.")

    service = _get_active_service(db, appointment.service_id)
    new_start = ensure_aware(new_start)
    now = now or now_local()
    try:
        available = slot_is_available(db, service, new_start, now=now, exclude_appointment_id=appointment.id)
    except CalendarError as exc:
        raise BookingError(exc.message) from exc
    if not available:
        raise BookingError("Il nuovo orario non è disponibile. Scegli un altro slot.")

    new_end = new_start + timedelta(minutes=service.duration_minutes)
    calendar = get_calendar_client()
    if calendar is not None and appointment.google_event_id:
        try:
            calendar.update_event(appointment.google_event_id, start=new_start, end=new_end)
        except CalendarError as exc:
            raise BookingError(exc.message) from exc

    appointment.start_at = new_start
    appointment.end_at = new_end
    appointment.reminder_sent_at = None
    db.commit()
    db.refresh(appointment)
    from app.reminder_scheduler import schedule_reminder_for_appointment

    schedule_reminder_for_appointment(appointment, db=db, now=now)
    db.refresh(appointment)
    return appointment


def greeting_name(appointment: Appointment, fallback: str = "") -> str:
    session = session_for(appointment.phone)
    if session.client_name:
        return session.client_name
    if not privacy_enabled():
        return appointment.client_name
    return fallback or appointment.display_code or appointment.client_name
