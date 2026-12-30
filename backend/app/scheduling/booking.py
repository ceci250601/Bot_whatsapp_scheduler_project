from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.calendar import CalendarError, get_calendar_client
from app.config import get_settings
from app.models import Appointment, Service
from app.phones import normalize_italian_mobile, normalize_phone
from app.privacy import (
    display_code_for_hash,
    hash_phone,
    looks_like_hash,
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


PRIVACY_PII_LIMITATION = (
    "Con la privacy attiva nome, telefono e note non restano sul server. "
    "Attiva Google Calendar per aggiornare nome e telefono sull'evento, "
    "oppure disattiva PRIVACY_MINIMAL_DB per salvarli in agenda. Le note non si possono conservare."
)


def _calendar_phone(appointment: Appointment) -> str:
    session = session_for(appointment.phone)
    if session.phone:
        return session.phone
    if not privacy_enabled() and appointment.phone and not looks_like_hash(appointment.phone):
        return appointment.phone
    calendar = get_calendar_client()
    if calendar is None or not appointment.google_event_id:
        return ""
    try:
        event = calendar.get_event(appointment.google_event_id)
    except CalendarError:
        return ""
    if isinstance(event, dict):
        private = ((event.get("extendedProperties") or {}).get("private") or {})
        return str(event.get("client_phone") or private.get("client_phone") or "")
    return ""


def _calendar_client_name(appointment: Appointment, fallback: str = "") -> str:
    session = session_for(appointment.phone)
    if session.client_name:
        return session.client_name
    if not privacy_enabled():
        return appointment.client_name or fallback
    calendar = get_calendar_client()
    if calendar is not None and appointment.google_event_id:
        try:
            from app.calendar.names import client_name_from_event
            from app.calendar.types import CalendarEvent

            raw = calendar.get_event(appointment.google_event_id)
            if isinstance(raw, dict) and "summary" in raw:
                event = CalendarEvent(
                    event_id=appointment.google_event_id,
                    summary=str(raw.get("summary") or ""),
                    description=str(raw.get("description") or ""),
                    start=ensure_aware(appointment.start_at),
                    end=ensure_aware(appointment.end_at),
                )
                name = client_name_from_event(event)
                if name:
                    return name
        except CalendarError:
            pass
    return fallback or appointment.display_code or appointment.client_name


def update_staff_appointment(
    db: Session,
    appointment_id: int,
    *,
    phone: str | None = None,
    client_name: str | None = None,
    service_id: int | None = None,
    start_at: datetime | None = None,
    notes: str | None = None,
    now: datetime | None = None,
) -> Appointment:
    appointment = db.get(Appointment, appointment_id)
    if appointment is None or appointment.status != "confirmed":
        raise BookingError("Appuntamento non trovato o già annullato.")

    now = now or now_local()
    current_start = ensure_aware(appointment.start_at)
    new_service_id = service_id if service_id is not None else appointment.service_id
    service = _get_active_service(db, new_service_id)
    new_start = as_local(start_at) if start_at is not None else current_start
    schedule_changed = new_service_id != appointment.service_id or ensure_aware(new_start) != current_start

    incoming_name = (client_name or "").strip() if client_name is not None else None
    if incoming_name is not None and len(incoming_name) < 2:
        raise BookingError("Inserisci un nome valido.")

    incoming_phone = (phone or "").strip() if phone is not None else ""
    real_phone = ""
    phone_changed = False
    if incoming_phone:
        try:
            real_phone = normalize_italian_mobile(incoming_phone)
        except ValueError as exc:
            raise BookingError(str(exc)) from exc
        phone_changed = storage_key(real_phone) != appointment.phone
    else:
        real_phone = _calendar_phone(appointment)

    current_name = _calendar_client_name(appointment)
    name_changed = bool(incoming_name) and incoming_name != current_name and incoming_name != appointment.client_name
    notes_changed = notes is not None and (notes or "") != (appointment.notes or "")
    pii_changed = name_changed or phone_changed or (notes_changed and not privacy_enabled())
    privacy_notes_attempt = privacy_enabled() and notes is not None and bool((notes or "").strip())

    if privacy_enabled() and (pii_changed or privacy_notes_attempt) and get_calendar_client() is None:
        if not schedule_changed:
            raise BookingError(PRIVACY_PII_LIMITATION)

    if schedule_changed:
        try:
            check = staff_start_is_available(
                db,
                service,
                new_start,
                now=now,
                exclude_appointment_id=appointment.id,
            )
        except CalendarError as exc:
            raise BookingError(exc.message) from exc
        if not check.available:
            raise BookingError(check.message)

    resolved_name = incoming_name if name_changed else current_name
    if not resolved_name:
        resolved_name = appointment.display_code or appointment.client_name
    resolved_phone = real_phone
    if phone_changed:
        remember_session(resolved_phone, client_name=resolved_name)
    elif resolved_name:
        remember_session(appointment.phone if privacy_enabled() else (resolved_phone or appointment.phone), client_name=resolved_name)

    new_end = new_start + timedelta(minutes=service.duration_minutes)
    calendar = get_calendar_client()
    if calendar is not None and appointment.google_event_id and (schedule_changed or pii_changed):
        try:
            calendar.update_event(
                appointment.google_event_id,
                start=new_start,
                end=new_end,
                summary=f"{service.name} — {resolved_name}",
                description=_event_description(resolved_name, resolved_phone, service.name),
                phone=resolved_phone,
            )
        except CalendarError as exc:
            raise BookingError(exc.message) from exc

    if schedule_changed:
        appointment.service_id = service.id
        appointment.service_name = service.name
        appointment.start_at = new_start
        appointment.end_at = new_end
        appointment.reminder_sent_at = None

    if not privacy_enabled():
        if name_changed:
            appointment.client_name = incoming_name or appointment.client_name
        if phone_changed:
            digest = hash_phone(resolved_phone)
            appointment.phone = storage_key(resolved_phone)
            appointment.phone_hash = digest
            appointment.display_code = display_code_for_hash(digest)
        if notes is not None:
            appointment.notes = notes or ""
    else:
        appointment.notes = ""
        if name_changed or phone_changed:
            # Il nome in chiaro resta sull'evento Calendar; sul DB resta il codice anonimo.
            appointment.client_name = appointment.display_code or appointment.client_name
            if phone_changed:
                digest = hash_phone(resolved_phone)
                appointment.phone = storage_key(resolved_phone)
                appointment.phone_hash = digest
                appointment.display_code = display_code_for_hash(digest)
                appointment.client_name = display_code_for_hash(digest)

    db.commit()
    db.refresh(appointment)
    if schedule_changed:
        from app.reminder_scheduler import schedule_reminder_for_appointment

        schedule_reminder_for_appointment(appointment, db=db, now=now)
        db.refresh(appointment)
    return appointment


def delete_appointment(db: Session, appointment_id: int) -> None:
    appointment = db.get(Appointment, appointment_id)
    if appointment is None:
        raise BookingError("Appuntamento non trovato.")
    calendar = get_calendar_client()
    event_id = appointment.google_event_id
    if calendar is not None and event_id:
        try:
            calendar.delete_event(event_id)
        except CalendarError as exc:
            raise BookingError(exc.message) from exc
    from app.models import ReminderLog

    db.query(ReminderLog).filter(ReminderLog.appointment_id == appointment.id).delete()
    db.delete(appointment)
    db.commit()
    from app.reminder_scheduler import cancel_reminder_job

    cancel_reminder_job(appointment_id)


def greeting_name(appointment: Appointment, fallback: str = "") -> str:
    session = session_for(appointment.phone)
    if session.client_name:
        return session.client_name
    if not privacy_enabled():
        return appointment.client_name
    return fallback or appointment.display_code or appointment.client_name
