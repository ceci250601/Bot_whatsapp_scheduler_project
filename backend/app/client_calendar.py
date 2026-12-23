"""Link calendario per la cliente: Google TEMPLATE e file .ics firmato.

Nessun template Meta: il bot inserisce URL nel messaggio di conferma.
Il contenuto dell'evento non include nome né telefono della cliente.
"""

from __future__ import annotations

import hashlib
import hmac
from datetime import datetime, timezone
from urllib.parse import quote, urlencode

from app.config import get_settings
from app.models import Appointment
from app.timeutils import ensure_aware

GOOGLE_TEMPLATE_BASE = "https://calendar.google.com/calendar/render"


def calendar_links_enabled() -> bool:
    return bool(get_settings().calendar_link_enabled)


def _signing_secret() -> bytes:
    settings = get_settings()
    secret = (settings.calendar_link_secret or settings.privacy_hash_pepper or "").strip()
    if not secret:
        raise RuntimeError("CALENDAR_LINK_SECRET o PRIVACY_HASH_PEPPER è obbligatorio per i link calendario")
    return secret.encode("utf-8")


def _service_name(appointment: Appointment) -> str:
    if appointment.service is not None:
        return appointment.service.name
    return appointment.service_name or "Trattamento"


def _event_title(appointment: Appointment) -> str:
    settings = get_settings()
    return f"{settings.studio_name} — {_service_name(appointment)}"


def _event_details(appointment: Appointment) -> str:
    settings = get_settings()
    return f"Appuntamento: {_service_name(appointment)} presso {settings.studio_name}."


def _as_utc(value: datetime) -> datetime:
    return ensure_aware(value).astimezone(timezone.utc)


def format_utc_compact(value: datetime) -> str:
    return _as_utc(value).strftime("%Y%m%dT%H%M%SZ")


def google_calendar_url(appointment: Appointment) -> str:
    settings = get_settings()
    params = {
        "action": "TEMPLATE",
        "text": _event_title(appointment),
        "dates": f"{format_utc_compact(appointment.start_at)}/{format_utc_compact(appointment.end_at)}",
        "details": _event_details(appointment),
        "ctz": settings.timezone,
    }
    location = (settings.studio_address or "").strip()
    if location:
        params["location"] = location
    return f"{GOOGLE_TEMPLATE_BASE}?{urlencode(params, quote_via=quote)}"


def sign_calendar_token(appointment_id: int) -> str:
    digest = hmac.new(
        _signing_secret(),
        f"calendar-ics:{int(appointment_id)}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"{int(appointment_id)}-{digest}"


def parse_calendar_token(token: str) -> int | None:
    raw = (token or "").strip()
    if raw.lower().endswith(".ics"):
        raw = raw[:-4]
    if "-" not in raw:
        return None
    appointment_id_raw, signature = raw.split("-", 1)
    if not appointment_id_raw.isdigit() or not signature:
        return None
    appointment_id = int(appointment_id_raw)
    expected = sign_calendar_token(appointment_id).split("-", 1)[1]
    if not hmac.compare_digest(expected, signature):
        return None
    return appointment_id


def public_base_url() -> str:
    return (get_settings().public_base_url or "").strip().rstrip("/")


def ics_download_url(appointment: Appointment) -> str | None:
    base = public_base_url()
    if not base:
        return None
    return f"{base}/calendar/{sign_calendar_token(appointment.id)}.ics"


def calendar_links_block(appointment: Appointment) -> str:
    if not calendar_links_enabled():
        return ""
    lines = ["", "Aggiungi al calendario:", google_calendar_url(appointment)]
    ics_url = ics_download_url(appointment)
    if ics_url:
        hours = max(0, int(get_settings().calendar_alert_hours_before))
        if hours:
            lines.append(
                f"File calendario per iPhone e altri calendari (promemoria {hours} ore prima):"
            )
        else:
            lines.append("File calendario per iPhone e altri calendari:")
        lines.append(ics_url)
    return "\n".join(lines)


def with_calendar_links(body: str, appointment: Appointment) -> str:
    extra = calendar_links_block(appointment)
    if not extra:
        return body
    return f"{body.rstrip()}{extra}"


def _ics_escape(value: str) -> str:
    return (
        (value or "")
        .replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
    )


def _fold_ics_line(line: str) -> str:
    encoded = line.encode("utf-8")
    if len(encoded) <= 75:
        return line
    chunks: list[str] = []
    remaining = line
    first = True
    while remaining:
        limit = 75 if first else 74
        piece = remaining
        while len(piece.encode("utf-8")) > limit:
            piece = piece[:-1]
        chunks.append(piece if first else f" {piece}")
        remaining = remaining[len(piece) :]
        first = False
    return "\r\n".join(chunks)


def build_ics(appointment: Appointment, *, now: datetime | None = None) -> str:
    settings = get_settings()
    stamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    uid = f"appointment-{appointment.id}@bot-whatsapp-scheduler"
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Studio Riflessologia//Bot WhatsApp//IT",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{format_utc_compact(stamp)}",
        f"DTSTART:{format_utc_compact(appointment.start_at)}",
        f"DTEND:{format_utc_compact(appointment.end_at)}",
        f"SUMMARY:{_ics_escape(_event_title(appointment))}",
        f"DESCRIPTION:{_ics_escape(_event_details(appointment))}",
    ]
    location = (settings.studio_address or "").strip()
    if location:
        lines.append(f"LOCATION:{_ics_escape(location)}")
    hours = max(0, int(settings.calendar_alert_hours_before))
    if hours:
        lines.extend(
            [
                "BEGIN:VALARM",
                "ACTION:DISPLAY",
                f"DESCRIPTION:{_ics_escape('Promemoria appuntamento')}",
                f"TRIGGER:-PT{hours}H",
                "END:VALARM",
            ]
        )
    lines.extend(["END:VEVENT", "END:VCALENDAR", ""])
    return "\r\n".join(_fold_ics_line(line) for line in lines)
