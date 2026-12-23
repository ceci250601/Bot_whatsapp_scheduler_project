from datetime import datetime

from sqlalchemy.orm import Session

from app.calendar import CalendarError
from app.config import get_settings
from app.conversation.engine import handle_incoming
from app.models import Conversation, Message
from app.phones import normalize_phone
from app.privacy import (
    display_code_for_hash,
    hash_phone,
    looks_like_hash,
    privacy_enabled,
    redact_text,
    remember_session,
    session_for,
    storage_key,
)
from app.whatsapp.factory import get_transport
from app.whatsapp.types import OutgoingMessage, text_message


def resolve_storage_key(identifier: str) -> str:
    return storage_key(identifier)


def get_or_create_conversation(db: Session, phone: str, profile_name: str = "") -> Conversation:
    if not looks_like_hash(phone):
        remember_session(phone, profile_name=profile_name)
        real_phone = normalize_phone(phone)
    else:
        real_phone = session_for(phone).phone
        if profile_name and real_phone:
            remember_session(real_phone, profile_name=profile_name)
    key = storage_key(phone)
    digest = hash_phone(real_phone) if real_phone else key
    conversation = db.get(Conversation, key)
    if conversation is None:
        conversation = Conversation(
            phone=key,
            phone_hash=digest,
            display_code=display_code_for_hash(digest),
            profile_name="" if privacy_enabled() else (profile_name or ""),
            client_name=display_code_for_hash(digest) if privacy_enabled() else "",
            state="idle",
            state_payload={},
        )
        db.add(conversation)
        db.commit()
        db.refresh(conversation)
    elif profile_name and not privacy_enabled() and not conversation.profile_name:
        conversation.profile_name = profile_name
        db.commit()
    return conversation


def _safe_body(conversation: Conversation | None, body: str, *, inbound_name: bool = False) -> str:
    if not privacy_enabled():
        return body
    if inbound_name:
        return "[nome cliente]"
    session = session_for(conversation.phone) if conversation else None
    redacted = body or ""
    display = (conversation.display_code if conversation else "") or "Cliente"
    if session:
        for secret in (session.client_name, session.profile_name):
            if secret and len(secret) >= 2:
                redacted = redacted.replace(secret, display)
        if session.phone:
            redacted = redacted.replace(session.phone, display)
    return redact_text(redacted)


def _privacy_payload(conversation: Conversation | None, payload: dict) -> dict:
    """Conserva pulsanti e liste della demo, senza testo con dati personali."""
    display = (conversation.display_code if conversation else "") or "Cliente"
    session = session_for(conversation.phone) if conversation else None

    def clean(value: str) -> str:
        text = value or ""
        if session:
            for secret in (session.client_name, session.profile_name, session.phone):
                if secret and len(secret) >= 2:
                    text = text.replace(secret, display)
        return redact_text(text)

    cleaned = {
        "kind": payload.get("kind") or "text",
        "body": clean(payload.get("body") or ""),
        "header": clean(payload.get("header") or ""),
        "footer": clean(payload.get("footer") or ""),
        "interactive_id": payload.get("interactive_id"),
        "redacted": True,
    }
    if payload.get("buttons"):
        cleaned["buttons"] = payload["buttons"]
    if payload.get("list_button"):
        cleaned["list_button"] = payload["list_button"]
    if payload.get("sections"):
        cleaned["sections"] = payload["sections"]
    return cleaned


def store_message(
    db: Session,
    *,
    phone: str,
    direction: str,
    sender: str,
    body: str,
    message_type: str = "text",
    payload: dict | None = None,
    wa_message_id: str | None = None,
    conversation: Conversation | None = None,
    inbound_name: bool = False,
) -> Message:
    key = storage_key(phone)
    safe_body = _safe_body(conversation, body, inbound_name=inbound_name)
    safe_payload = payload or {}
    if privacy_enabled():
        safe_payload = _privacy_payload(conversation, safe_payload)
    message = Message(
        phone=key,
        direction=direction,
        sender=sender,
        body=safe_body,
        message_type=message_type,
        payload=safe_payload,
        wa_message_id=wa_message_id,
    )
    db.add(message)
    db.commit()
    db.refresh(message)
    return message


def already_processed(db: Session, wa_message_id: str | None) -> bool:
    if not wa_message_id:
        return False
    return db.query(Message).filter(Message.wa_message_id == wa_message_id).first() is not None


def process_incoming(
    db: Session,
    *,
    phone: str,
    text: str = "",
    interactive_id: str | None = None,
    interactive_title: str | None = None,
    profile_name: str = "",
    wa_message_id: str | None = None,
    now: datetime | None = None,
    deliver: bool = True,
) -> list[OutgoingMessage]:
    real_phone = normalize_phone(phone)
    remember_session(real_phone, profile_name=profile_name)
    if already_processed(db, wa_message_id):
        return []

    conversation = get_or_create_conversation(db, real_phone, profile_name)
    mapped_id = interactive_id or _choice_from_number(conversation, text)
    display = text or interactive_title or mapped_id or ""
    store_message(
        db,
        phone=real_phone,
        direction="inbound",
        sender="client",
        body=display,
        message_type="interactive" if mapped_id else "text",
        payload={"interactive_id": mapped_id, "text": text},
        wa_message_id=wa_message_id,
        conversation=conversation,
        inbound_name=conversation.state == "booking_name" and not mapped_id,
    )

    try:
        replies = handle_incoming(
            db,
            conversation,
            text=text,
            interactive_id=mapped_id,
            now=now,
        )
    except CalendarError as exc:
        replies = [text_message(exc.message)]
    _store_choices(conversation, replies)
    db.commit()

    transport = get_transport()
    settings = get_settings()
    stored: list[OutgoingMessage] = []
    for reply in replies:
        body = reply.as_plain_text() if settings.is_twilio_sandbox else reply.body
        store_message(
            db,
            phone=real_phone,
            direction="outbound",
            sender="bot",
            body=body,
            message_type=reply.kind,
            payload=reply.as_demo_dict(),
            conversation=conversation,
        )
        if deliver:
            transport.send(real_phone, reply)
        stored.append(reply)
    return stored


def _choice_from_number(conversation: Conversation, text: str) -> str | None:
    raw = (text or "").strip().rstrip(".)")
    if not raw.isdigit():
        return None
    choices = (conversation.state_payload or {}).get("_choices") or {}
    return choices.get(raw)


def _store_choices(conversation: Conversation, replies: list[OutgoingMessage]) -> None:
    payload = dict(conversation.state_payload or {})
    choices: dict[str, str] = {}
    for reply in replies:
        mapped = reply.choice_map()
        if mapped:
            choices = mapped
    if choices:
        payload["_choices"] = choices
    else:
        payload.pop("_choices", None)
    conversation.state_payload = payload


def send_operator_message(db: Session, phone: str, text: str, *, deliver: bool = True) -> Message:
    key = storage_key(phone)
    conversation = db.get(Conversation, key) or get_or_create_conversation(db, phone)
    if not conversation.handover_active:
        conversation.handover_active = True
        conversation.state = "handover"
        db.commit()
    message = store_message(
        db,
        phone=key,
        direction="outbound",
        sender="operator",
        body=text,
        message_type="text",
        payload={"kind": "text", "body": text},
        conversation=conversation,
    )
    real_phone = session_for(key).phone
    if deliver and real_phone:
        get_transport().send(real_phone, text_message(text))
    elif deliver and not privacy_enabled():
        get_transport().send(normalize_phone(phone), text_message(text))
    return message


def set_handover(db: Session, phone: str, active: bool) -> Conversation:
    key = storage_key(phone)
    conversation = db.get(Conversation, key) or get_or_create_conversation(db, phone)
    conversation.handover_active = active
    conversation.state = "handover" if active else "idle"
    if not active:
        conversation.state_payload = {}
    db.commit()
    db.refresh(conversation)
    if not active:
        reply = text_message("L'operatrice ha riattivato l'assistente automatico. Scrivi MENU per continuare.")
        store_message(
            db,
            phone=key,
            direction="outbound",
            sender="bot",
            body=reply.body,
            message_type="text",
            payload=reply.as_demo_dict(),
            conversation=conversation,
        )
        real_phone = session_for(key).phone
        if real_phone:
            get_transport().send(real_phone, reply)
        elif not privacy_enabled():
            get_transport().send(conversation.phone, reply)
    return conversation
