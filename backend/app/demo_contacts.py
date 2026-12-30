"""Contatti della chat demo: preset da variabili d'ambiente e pulizia dei numeri fittizi."""

from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from app.calendar.names import live_name_for_appointment, live_names_by_event_id
from app.config import get_settings
from app.models import Appointment, Conversation, Message, ReminderLog
from app.phones import normalize_phone
from app.privacy import hash_phone, looks_like_hash, privacy_enabled, storage_key
from app.reminder_scheduler import cancel_reminder_job

logger = logging.getLogger(__name__)

# Numeri fittizi usati in passato come preset della chat demo. Non sono clienti reali.
SEEDED_DEMO_PHONES = ("393331110001", "393332220002", "393333330003")
SEEDED_DEMO_NAMES = ("Maria Rossi", "Luca Bianchi", "Giulia Verdi")


def normalize_demo_phone(raw: str) -> str:
    try:
        return normalize_phone(raw)
    except ValueError:
        return ""


def configured_demo_contact() -> dict[str, str] | None:
    settings = get_settings()
    phone = normalize_demo_phone(settings.demo_contact_phone)
    name = (settings.demo_contact_name or "").strip()
    if not phone:
        return None
    return {"phone": phone, "name": name}


def _usable_name(value: str) -> str:
    name = (value or "").strip()
    if not name or name.startswith("Cliente #"):
        return ""
    return name


def resolve_demo_contact(db: Session, raw_phone: str) -> dict[str, str]:
    phone = normalize_demo_phone(raw_phone)
    if not phone:
        return {"phone": "", "name": "", "label": ""}

    preset = configured_demo_contact()
    if preset and preset["phone"] == phone and preset["name"]:
        return {"phone": phone, "name": preset["name"], "label": f"{preset['name']} · {phone}"}

    name = ""
    key = storage_key(phone)
    if not privacy_enabled():
        conversation = db.get(Conversation, key)
        if conversation is not None:
            name = _usable_name(conversation.client_name) or _usable_name(conversation.profile_name)
        if not name:
            appointment = (
                db.query(Appointment)
                .filter(Appointment.phone == key)
                .order_by(Appointment.start_at.desc())
                .first()
            )
            if appointment is not None:
                name = _usable_name(appointment.client_name)
    elif get_settings().google_calendar_enabled:
        appointments = (
            db.query(Appointment)
            .filter(Appointment.phone == key, Appointment.google_event_id.isnot(None))
            .order_by(Appointment.start_at.desc())
            .all()
        )
        live_names = live_names_by_event_id(appointments)
        for appointment in appointments:
            name = _usable_name(live_name_for_appointment(appointment, live_names))
            if name:
                break

    label = f"{name} · {phone}" if name else phone
    return {"phone": phone, "name": name, "label": label}


def _seeded_storage_keys() -> set[str]:
    keys = set(SEEDED_DEMO_PHONES)
    settings = get_settings()
    if settings.privacy_hash_pepper:
        for phone in SEEDED_DEMO_PHONES:
            keys.add(hash_phone(phone))
    return keys


def purge_seeded_demo_contacts(db: Session) -> int:
    """Rimuove chat e appuntamenti dei soli numeri fittizi della vecchia demo."""
    keys = _seeded_storage_keys()
    removed = 0

    appointments = db.query(Appointment).filter(Appointment.phone.in_(keys)).all()
    for appointment in appointments:
        db.query(ReminderLog).filter(ReminderLog.appointment_id == appointment.id).delete()
        cancel_reminder_job(appointment.id)
        db.delete(appointment)
        removed += 1

    messages = db.query(Message).filter(Message.phone.in_(keys)).all()
    for message in messages:
        db.delete(message)
        removed += 1

    conversations = db.query(Conversation).filter(Conversation.phone.in_(keys)).all()
    for conversation in conversations:
        db.delete(conversation)
        removed += 1

    # Conversazioni rimaste con il nome fittizio ma senza il numero seed, solo se il nome è uno dei preset.
    leftovers = (
        db.query(Conversation)
        .filter(Conversation.client_name.in_(SEEDED_DEMO_NAMES) | Conversation.profile_name.in_(SEEDED_DEMO_NAMES))
        .all()
    )
    for conversation in leftovers:
        if conversation.phone in keys or looks_like_hash(conversation.phone):
            continue
        if normalize_demo_phone(conversation.phone) in SEEDED_DEMO_PHONES:
            db.query(Message).filter(Message.phone == conversation.phone).delete()
            db.delete(conversation)
            removed += 1

    if removed:
        db.commit()
        logger.info("Rimossi %s record dei contatti demo fittizi", removed)
    return removed
