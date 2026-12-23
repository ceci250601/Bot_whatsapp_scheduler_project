"""Promemoria automatici prima dell'appuntamento."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy.orm import Session, joinedload

from app.calendar import CalendarError, get_calendar_client
from app.config import get_settings
from app.inbound import store_message
from app.models import Appointment, Conversation, utcnow
from app.phones import normalize_phone
from app.privacy import looks_like_hash, privacy_enabled
from app.timeutils import combine_local, ensure_aware, format_day, format_time, now_local, tz
from app.whatsapp.cloud import CloudApiTransport
from app.whatsapp.factory import get_transport
from app.whatsapp.types import text_message

logger = logging.getLogger(__name__)

_PHONE_LINE = re.compile(r"(?im)^(?:Telefono|Tel\.?|Phone)\s*:\s*(\+?[\d\s()./-]{8,})\s*$")


@dataclass
class ReminderRunResult:
    sent: int = 0
    skipped: int = 0
    failed: int = 0
    hours_before: int = 20
    include_tomorrow: bool = False

    def as_dict(self) -> dict:
        return {
            "sent": self.sent,
            "skipped": self.skipped,
            "failed": self.failed,
            "hours_before": self.hours_before,
            "include_tomorrow": self.include_tomorrow,
        }


def reminder_message(appointment: Appointment, *, now: datetime | None = None) -> str:
    settings = get_settings()
    local_start = ensure_aware(appointment.start_at)
    current = ensure_aware(now or now_local())
    day = local_start.date()
    today = current.date()
    if day == today:
        when = f"oggi {format_day(day)}"
    elif day == today + timedelta(days=1):
        when = f"domani {format_day(day)}"
    else:
        when = format_day(day)
    service_name = (
        appointment.service.name
        if appointment.service is not None
        else (appointment.service_name or "il trattamento")
    )
    return (
        f"Promemoria: {when} alle {format_time(local_start)} hai il tuo appuntamento "
        f"per {service_name} presso {settings.studio_name}. "
        f"Se hai bisogno di spostarlo o annullarlo, scrivi MENU."
    )


def extract_phone_from_calendar_event(event: dict | None) -> str | None:
    if not event:
        return None
    candidates: list[str] = []
    private = ((event.get("extendedProperties") or {}).get("private") or {})
    for raw in (event.get("client_phone"), private.get("client_phone")):
        if raw:
            candidates.append(str(raw))
    description = event.get("description") or ""
    match = _PHONE_LINE.search(description)
    if match:
        candidates.append(match.group(1))
    for raw in candidates:
        try:
            return normalize_phone(raw)
        except ValueError:
            continue
    return None


def select_due_appointments(
    db: Session,
    *,
    now: datetime | None = None,
    include_tomorrow: bool = False,
) -> list[Appointment]:
    settings = get_settings()
    current = ensure_aware(now or now_local())
    window_end = current + timedelta(hours=settings.reminder_hours_before)
    query = (
        db.query(Appointment)
        .options(joinedload(Appointment.service))
        .filter(
            Appointment.status == "confirmed",
            Appointment.reminder_sent_at.is_(None),
            Appointment.start_at > current,
        )
    )
    due = query.filter(Appointment.start_at <= window_end).order_by(Appointment.start_at).all()
    if not include_tomorrow:
        return due

    tomorrow = current.astimezone(tz()).date() + timedelta(days=1)
    day_start = combine_local(tomorrow, datetime.min.time())
    day_end = day_start + timedelta(days=1)
    extra = (
        query.filter(Appointment.start_at >= day_start, Appointment.start_at < day_end)
        .order_by(Appointment.start_at)
        .all()
    )
    seen = {item.id for item in due}
    merged = list(due)
    for item in extra:
        if item.id not in seen:
            merged.append(item)
            seen.add(item.id)
    merged.sort(key=lambda item: ensure_aware(item.start_at))
    return merged


def _phone_from_calendar(appointment: Appointment) -> str | None:
    if not appointment.google_event_id:
        logger.warning(
            "Promemoria saltato per appuntamento %s: manca google_event_id per recuperare il telefono",
            appointment.id,
        )
        return None
    calendar = get_calendar_client()
    if calendar is None:
        logger.warning(
            "Promemoria saltato per appuntamento %s: Google Calendar non è disponibile",
            appointment.id,
        )
        return None
    try:
        event = calendar.get_event(appointment.google_event_id)
    except CalendarError:
        logger.warning(
            "Promemoria saltato per appuntamento %s: impossibile leggere l'evento Google Calendar",
            appointment.id,
        )
        return None
    phone = extract_phone_from_calendar_event(event)
    if not phone:
        logger.warning(
            "Promemoria saltato per appuntamento %s: telefono non trovato sull'evento Google Calendar",
            appointment.id,
        )
    return phone


def resolve_delivery_phone(appointment: Appointment) -> str | None:
    settings = get_settings()
    if settings.mode == "demo":
        return appointment.phone
    if not privacy_enabled():
        stored = (appointment.phone or "").strip()
        if stored and not looks_like_hash(stored):
            try:
                return normalize_phone(stored)
            except ValueError:
                logger.warning(
                    "Promemoria saltato per appuntamento %s: telefono in archivio non valido",
                    appointment.id,
                )
                return None
        logger.warning(
            "Promemoria saltato per appuntamento %s: telefono in chiaro non disponibile",
            appointment.id,
        )
        return None
    if settings.google_calendar_enabled:
        return _phone_from_calendar(appointment)
    logger.warning(
        "Promemoria saltato per appuntamento %s: PRIVACY_MINIMAL_DB=true senza Google Calendar, "
        "nessun telefono recapitabile in modalità %s",
        appointment.id,
        settings.mode,
    )
    return None


def _deliver(db: Session, appointment: Appointment, phone: str, body: str) -> None:
    settings = get_settings()
    if settings.mode == "demo":
        conversation = db.get(Conversation, appointment.phone)
        store_message(
            db,
            phone=appointment.phone,
            direction="outbound",
            sender="bot",
            body=body,
            message_type="text",
            payload={"kind": "text", "body": body, "reminder": True},
            conversation=conversation,
        )
        return

    transport = get_transport(settings)
    template_name = (settings.whatsapp_reminder_template_name or "").strip()
    if settings.is_cloud_api and template_name:
        if not isinstance(transport, CloudApiTransport):
            raise RuntimeError("Trasporto Cloud API non disponibile per il template di promemoria")
        local_start = ensure_aware(appointment.start_at)
        service_name = (
            appointment.service.name
            if appointment.service is not None
            else (appointment.service_name or "trattamento")
        )
        transport.send_template(
            phone,
            name=template_name,
            language=settings.whatsapp_reminder_template_lang or "it",
            body_parameters=[service_name, format_day(local_start.date()), format_time(local_start)],
        )
        return
    transport.send(phone, text_message(body))


def run_due_reminders(
    db: Session,
    *,
    now: datetime | None = None,
    include_tomorrow: bool = False,
) -> ReminderRunResult:
    settings = get_settings()
    current = ensure_aware(now or now_local())
    result = ReminderRunResult(
        hours_before=settings.reminder_hours_before,
        include_tomorrow=include_tomorrow,
    )
    appointments = select_due_appointments(db, now=current, include_tomorrow=include_tomorrow)
    for appointment in appointments:
        body = reminder_message(appointment, now=current)
        try:
            if settings.mode == "demo":
                _deliver(db, appointment, appointment.phone, body)
            else:
                phone = resolve_delivery_phone(appointment)
                if not phone:
                    result.skipped += 1
                    continue
                _deliver(db, appointment, phone, body)
            appointment.reminder_sent_at = utcnow()
            db.commit()
            result.sent += 1
        except Exception:  # noqa: BLE001
            db.rollback()
            logger.exception("Invio promemoria non riuscito per appuntamento %s", appointment.id)
            result.failed += 1
    return result
