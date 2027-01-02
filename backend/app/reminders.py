"""Promemoria automatici prima dell'appuntamento."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta

import httpx
from sqlalchemy.orm import Session, joinedload

from app.calendar import CalendarError, get_calendar_client
from app.config import get_settings
from app.inbound import store_message
from app.models import Appointment, Conversation, ReminderLog, utcnow
from app.phones import normalize_phone
from app.privacy import looks_like_hash, privacy_enabled, redact_text
from app.timeutils import combine_local, ensure_aware, format_datetime, format_day, format_time, now_local, tz
from app.whatsapp.cloud import CloudApiTransport
from app.whatsapp.factory import get_transport
from app.whatsapp.twilio import TwilioTransport
from app.whatsapp.types import text_message

logger = logging.getLogger(__name__)

_PHONE_LINE = re.compile(r"(?im)^(?:Telefono|Tel\.?|Phone)\s*:\s*(\+?[\d\s()./-]{8,})\s*$")
DEFAULT_TWILIO_REMINDER_VARIABLES = {"1": "date", "2": "time"}
TWILIO_REMINDER_FIELDS = ("date", "time", "service", "studio", "datetime")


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


def _service_name(appointment: Appointment, *, fallback: str = "il trattamento") -> str:
    if appointment.service is not None:
        return appointment.service.name
    return appointment.service_name or fallback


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
    service_name = _service_name(appointment)
    return (
        f"Promemoria: {when} alle {format_time(local_start)} hai il tuo appuntamento "
        f"per {service_name} presso {settings.studio_name}. "
        f"Se hai bisogno di spostarlo o annullarlo, scrivi MENU."
    )


def reminder_template_fields(appointment: Appointment) -> dict[str, str]:
    settings = get_settings()
    local_start = ensure_aware(appointment.start_at)
    return {
        "date": format_day(local_start.date()),
        "time": format_time(local_start),
        "service": _service_name(appointment, fallback="trattamento"),
        "studio": settings.studio_name,
        "datetime": format_datetime(local_start),
    }


def parse_twilio_content_variable_mapping(raw: str | None) -> dict[str, str]:
    text = (raw or "").strip()
    if not text:
        return dict(DEFAULT_TWILIO_REMINDER_VARIABLES)
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError("TWILIO_REMINDER_CONTENT_VARIABLES deve essere un JSON oggetto") from exc
    if not isinstance(parsed, dict):
        raise ValueError("TWILIO_REMINDER_CONTENT_VARIABLES deve essere un JSON oggetto")
    mapping: dict[str, str] = {}
    for key, value in parsed.items():
        field = str(value).strip()
        if field not in TWILIO_REMINDER_FIELDS:
            allowed = ", ".join(TWILIO_REMINDER_FIELDS)
            raise ValueError(
                f"Campo template Twilio non supportato: {field}. Valori ammessi: {allowed}"
            )
        mapping[str(key)] = field
    return mapping


def twilio_reminder_content_variables(appointment: Appointment) -> dict[str, str]:
    settings = get_settings()
    mapping = parse_twilio_content_variable_mapping(settings.twilio_reminder_content_variables)
    fields = reminder_template_fields(appointment)
    return {key: fields[field] for key, field in mapping.items()}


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


def reminder_channel() -> str:
    settings = get_settings()
    if settings.mode == "demo":
        return "demo"
    if settings.is_twilio_sandbox:
        if (settings.twilio_reminder_content_sid or "").strip():
            return "twilio_template"
        return "twilio_testo"
    if settings.is_cloud_api:
        if (settings.whatsapp_reminder_template_name or "").strip():
            return "cloud_api_template"
        return "cloud_api_testo"
    return settings.mode or "demo"


def _provider_message_id(result: dict | None) -> str:
    if not isinstance(result, dict):
        return ""
    if result.get("sid"):
        return str(result["sid"])
    messages = result.get("messages") or []
    if messages and isinstance(messages[0], dict) and messages[0].get("id"):
        return str(messages[0]["id"])
    return ""


def reminder_error_detail(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        body = (exc.response.text or "").strip()
        try:
            payload = exc.response.json()
        except Exception:  # noqa: BLE001
            payload = None
        if isinstance(payload, dict):
            code = payload.get("code") or payload.get("error_code")
            message = payload.get("message") or payload.get("error_message") or ""
            if isinstance(payload.get("error"), dict):
                code = code or payload["error"].get("code")
                message = message or payload["error"].get("message") or ""
            if code or message:
                return redact_text(f"{code}: {message}".strip(": "))
        return redact_text(f"HTTP {exc.response.status_code}: {body[:300]}")
    return redact_text(str(exc) or exc.__class__.__name__)


def record_reminder_log(
    db: Session,
    appointment: Appointment,
    *,
    trigger: str,
    outcome: str,
    error_detail: str = "",
    provider_message_id: str = "",
    delivery_status: str = "",
    attempted_at: datetime | None = None,
) -> ReminderLog:
    entry = ReminderLog(
        appointment_id=appointment.id,
        attempted_at=attempted_at or utcnow(),
        trigger=trigger,
        channel=reminder_channel(),
        outcome=outcome,
        error_detail=redact_text(error_detail or ""),
        provider_message_id=(provider_message_id or "")[:128],
        delivery_status=(delivery_status or "")[:24],
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


def _deliver(db: Session, appointment: Appointment, phone: str, body: str) -> dict:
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
        return {}

    transport = get_transport(settings)
    template_name = (settings.whatsapp_reminder_template_name or "").strip()
    if settings.is_cloud_api and template_name:
        if not isinstance(transport, CloudApiTransport):
            raise RuntimeError("Trasporto Cloud API non disponibile per il template di promemoria")
        local_start = ensure_aware(appointment.start_at)
        return transport.send_template(
            phone,
            name=template_name,
            language=settings.whatsapp_reminder_template_lang or "it",
            body_parameters=[
                _service_name(appointment, fallback="trattamento"),
                format_day(local_start.date()),
                format_time(local_start),
            ],
        )

    content_sid = (settings.twilio_reminder_content_sid or "").strip()
    if settings.is_twilio_sandbox and content_sid:
        if not isinstance(transport, TwilioTransport):
            raise RuntimeError("Trasporto Twilio non disponibile per il template di promemoria")
        result = transport.send_content(
            phone,
            content_sid=content_sid,
            content_variables=twilio_reminder_content_variables(appointment),
        )
        _ensure_delivery_succeeded(result)
        return result

    result = transport.send(phone, text_message(body))
    _ensure_delivery_succeeded(result)
    return result


def _ensure_delivery_succeeded(result: dict | None) -> None:
    if isinstance(result, dict) and result.get("skipped"):
        raise RuntimeError(
            "Invio Twilio saltato: TWILIO_ACCOUNT_SID e TWILIO_AUTH_TOKEN sono obbligatori "
            "per recapitare il promemoria"
        )


def reminder_is_eligible(appointment: Appointment | None, *, now: datetime | None = None) -> bool:
    if appointment is None or appointment.status != "confirmed":
        return False
    if appointment.reminder_sent_at is not None:
        return False
    current = ensure_aware(now or now_local())
    return ensure_aware(appointment.start_at) > current


def _automatic_still_pending(appointment: Appointment, *, now: datetime) -> bool:
    if appointment.reminder_sent_at is not None:
        return False
    from app.reminder_scheduler import reminder_trigger_at

    return reminder_trigger_at(appointment.start_at) > ensure_aware(now)


def send_one_reminder(
    db: Session,
    appointment: Appointment,
    *,
    now: datetime | None = None,
    force: bool = False,
    trigger: str = "automatico",
) -> str:
    """Invia un singolo promemoria. Torna sent, skipped, failed oppure ignored."""
    settings = get_settings()
    current = ensure_aware(now or now_local())
    db.refresh(appointment)
    if force:
        if appointment.status != "confirmed" or ensure_aware(appointment.start_at) <= current:
            return "ignored"
    elif not reminder_is_eligible(appointment, now=current):
        return "ignored"
    keep_automatic = force and _automatic_still_pending(appointment, now=current)
    body = reminder_message(appointment, now=current)
    attempted_at = utcnow()
    try:
        if settings.mode == "demo":
            result = _deliver(db, appointment, appointment.phone, body)
        else:
            phone = resolve_delivery_phone(appointment)
            if not phone:
                record_reminder_log(
                    db,
                    appointment,
                    trigger=trigger,
                    outcome="fallito",
                    error_detail="Telefono non recapitabile",
                    attempted_at=attempted_at,
                )
                return "skipped"
            result = _deliver(db, appointment, phone, body)
        if not keep_automatic:
            appointment.reminder_sent_at = attempted_at
        db.commit()
        record_reminder_log(
            db,
            appointment,
            trigger=trigger,
            outcome="inviato",
            provider_message_id=_provider_message_id(result),
            delivery_status=str((result or {}).get("status") or ("queued" if _provider_message_id(result) else "")),
            attempted_at=attempted_at,
        )
        return "sent"
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.exception("Invio promemoria non riuscito per appuntamento %s", appointment.id)
        record_reminder_log(
            db,
            appointment,
            trigger=trigger,
            outcome="fallito",
            error_detail=reminder_error_detail(exc),
            attempted_at=attempted_at,
        )
        return "failed"


class ForcedReminderError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def send_forced_reminder(
    db: Session,
    appointment_id: int,
    *,
    now: datetime | None = None,
) -> tuple[Appointment, ReminderLog]:
    appointment = db.get(Appointment, appointment_id)
    if appointment is None:
        raise ForcedReminderError("Appuntamento non trovato.")
    if appointment.status != "confirmed":
        raise ForcedReminderError("Questo appuntamento è stato annullato: il promemoria non può essere inviato.")
    current = ensure_aware(now or now_local())
    if ensure_aware(appointment.start_at) <= current:
        raise ForcedReminderError("Questo appuntamento è già passato: il promemoria non può essere inviato.")

    already_sent = appointment.reminder_sent_at is not None
    keep_automatic = _automatic_still_pending(appointment, now=current)
    outcome = send_one_reminder(
        db,
        appointment,
        now=current,
        force=True,
        trigger="manuale_singolo",
    )
    db.refresh(appointment)
    log = (
        db.query(ReminderLog)
        .filter(ReminderLog.appointment_id == appointment.id)
        .order_by(ReminderLog.id.desc())
        .first()
    )
    if log is None:
        raise ForcedReminderError("Invio del promemoria non riuscito.")
    if outcome == "sent" and not keep_automatic:
        from app.reminder_scheduler import cancel_reminder_job

        cancel_reminder_job(appointment.id)
    elif outcome == "sent" and keep_automatic and already_sent:
        appointment.reminder_sent_at = appointment.reminder_sent_at
    return appointment, log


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
        outcome = send_one_reminder(db, appointment, now=current, trigger="manuale_globale")
        if outcome == "sent":
            result.sent += 1
            from app.reminder_scheduler import cancel_reminder_job

            cancel_reminder_job(appointment.id)
        elif outcome == "skipped":
            result.skipped += 1
        elif outcome == "failed":
            result.failed += 1
    return result
