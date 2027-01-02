"""Esito finale dei promemoria Twilio: callback, polling e messaggi in italiano."""

from __future__ import annotations

import logging
from datetime import timedelta
from urllib.parse import urlparse

import httpx
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import ReminderLog, utcnow

logger = logging.getLogger(__name__)

PENDING_STATUSES = {"", "accepted", "queued", "sending", "sent", "delivered"}
STATUS_RANK = {
    "": 0,
    "accepted": 1,
    "queued": 1,
    "sending": 2,
    "sent": 3,
    "delivered": 4,
    "read": 5,
    "undelivered": 6,
    "failed": 6,
}
# Polling Twilio diretto ad ogni richiesta: nessun cache, massima reattività
# Il webhook Twilio aggiorna il DB in tempo reale, ma il polling garantisce
# che anche se il webhook fallisce, lo stato viene aggiornato entro ~1-2 secondi.


def reset_delivery_poll_cache() -> None:
    """Compatibilità con il codice esistente: non fa più nulla."""
    return None


def status_callback_url() -> str:
    settings = get_settings()
    base = ""
    if settings.twilio_webhook_url:
        parsed = urlparse(settings.twilio_webhook_url)
        if parsed.scheme and parsed.netloc:
            base = f"{parsed.scheme}://{parsed.netloc}"
    if not base and settings.public_base_url:
        base = settings.public_base_url.rstrip("/")
    if not base:
        return ""
    return f"{base}/webhook/twilio/status"


def delivery_hint(error_code: str, fallback: str = "") -> str:
    code = str(error_code or "").strip()
    if code == "63016":
        return "fuori dalla finestra di 24 ore: la cliente deve aver scritto nelle ultime 24 ore (limite dell'account di prova)"
    if code == "63015":
        return "iscrizione alla sandbox scaduta o numero non collegato: la cliente deve riscrivere il codice di join"
    return (fallback or "").strip()


def can_advance(current: str, incoming: str) -> bool:
    current_rank = STATUS_RANK.get((current or "").strip().lower(), 0)
    incoming_rank = STATUS_RANK.get((incoming or "").strip().lower(), 0)
    if incoming_rank <= 0:
        return False
    if current_rank >= STATUS_RANK["delivered"] and incoming_rank < current_rank:
        return False
    return incoming_rank > current_rank


def apply_delivery_update(
    db: Session,
    *,
    message_sid: str,
    status: str,
    error_code: str = "",
    error_message: str = "",
) -> ReminderLog | None:
    sid = (message_sid or "").strip()
    incoming = (status or "").strip().lower()
    if not sid or not incoming:
        return None
    entry = (
        db.query(ReminderLog)
        .filter(ReminderLog.provider_message_id == sid)
        .order_by(ReminderLog.id.desc())
        .first()
    )
    if entry is None:
        return None
    if not can_advance(entry.delivery_status, incoming):
        return entry
    entry.delivery_status = incoming
    code = str(error_code or "").strip()
    if code:
        entry.error_code = code[:16]
    hint = delivery_hint(code, error_message)
    if hint and incoming in {"undelivered", "failed"}:
        entry.error_detail = hint
        entry.outcome = "fallito"
    entry.delivery_checked_at = utcnow()
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


def fetch_twilio_message(message_sid: str) -> dict:
    settings = get_settings()
    url = (
        f"https://api.twilio.com/2010-04-01/Accounts/"
        f"{settings.twilio_account_sid}/Messages/{message_sid}.json"
    )
    with httpx.Client(timeout=15.0) as client:
        response = client.get(url, auth=(settings.twilio_account_sid, settings.twilio_auth_token))
    response.raise_for_status()
    payload = response.json()
    return payload if isinstance(payload, dict) else {}


def refresh_pending_twilio_logs(db: Session) -> None:
    settings = get_settings()
    if not settings.twilio_account_sid or not settings.twilio_auth_token:
        return
    cutoff = utcnow() - timedelta(hours=48)
    rows = (
        db.query(ReminderLog)
        .filter(
            ReminderLog.attempted_at >= cutoff,
            ReminderLog.provider_message_id != "",
            ReminderLog.channel.in_(("twilio_template", "twilio_testo")),
        )
        .all()
    )
    for entry in rows:
        status = (entry.delivery_status or "").strip().lower()
        if status not in PENDING_STATUSES:
            continue
        sid = entry.provider_message_id
        try:
            payload = fetch_twilio_message(sid)
        except Exception:  # noqa: BLE001
            logger.exception("Lettura esito Twilio non riuscita per %s", sid)
            continue
        apply_delivery_update(
            db,
            message_sid=sid,
            status=str(payload.get("status") or ""),
            error_code=str(payload.get("error_code") or ""),
            error_message=str(payload.get("error_message") or ""),
        )
