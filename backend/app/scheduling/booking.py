from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.models import Appointment, Service
from app.phones import normalize_phone
from app.scheduling.slots import slot_is_available
from app.timeutils import ensure_aware, now_local


class BookingError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def _get_active_service(db: Session, service_id: int) -> Service:
    service = db.get(Service, service_id)
    if service is None or not service.active:
        raise BookingError("Il servizio selezionato non è disponibile.")
    return service


def create_appointment(
    db: Session,
    *,
    phone: str,
    client_name: str,
    service_id: int,
    start_at: datetime,
    notes: str = "",
    now: datetime | None = None,
) -> Appointment:
    phone = normalize_phone(phone)
    client_name = (client_name or "").strip()
    if len(client_name) < 2:
        raise BookingError("Inserisci un nome valido.")

    service = _get_active_service(db, service_id)
    start_at = ensure_aware(start_at)
    now = now or now_local()

    if not slot_is_available(db, service, start_at, now=now):
        raise BookingError("Questo orario non è più disponibile. Scegli un altro slot.")

    end_at = start_at + timedelta(minutes=service.duration_minutes)
    appointment = Appointment(
        phone=phone,
        client_name=client_name,
        service_id=service.id,
        start_at=start_at,
        end_at=end_at,
        status="confirmed",
        notes=notes or "",
    )
    db.add(appointment)
    db.commit()
    db.refresh(appointment)
    return appointment


def cancel_appointment(db: Session, appointment_id: int, *, phone: str | None = None) -> Appointment:
    appointment = db.get(Appointment, appointment_id)
    if appointment is None:
        raise BookingError("Appuntamento non trovato.")
    if phone is not None and appointment.phone != normalize_phone(phone):
        raise BookingError("Questo appuntamento non appartiene a questo numero.")
    if appointment.status == "cancelled":
        raise BookingError("L'appuntamento è già stato annullato.")
    appointment.status = "cancelled"
    db.commit()
    db.refresh(appointment)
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
    if phone is not None and appointment.phone != normalize_phone(phone):
        raise BookingError("Questo appuntamento non appartiene a questo numero.")

    service = _get_active_service(db, appointment.service_id)
    new_start = ensure_aware(new_start)
    now = now or now_local()
    if not slot_is_available(db, service, new_start, now=now, exclude_appointment_id=appointment.id):
        raise BookingError("Il nuovo orario non è disponibile. Scegli un altro slot.")

    appointment.start_at = new_start
    appointment.end_at = new_start + timedelta(minutes=service.duration_minutes)
    db.commit()
    db.refresh(appointment)
    return appointment
