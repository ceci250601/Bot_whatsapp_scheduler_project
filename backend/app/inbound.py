from datetime import datetime

from sqlalchemy.orm import Session

from app.config import get_settings
from app.conversation.engine import handle_incoming
from app.models import Conversation, Message
from app.phones import normalize_phone
from app.whatsapp.factory import get_transport
from app.whatsapp.types import OutgoingMessage, text_message


def get_or_create_conversation(db: Session, phone: str, profile_name: str = "") -> Conversation:
    phone = normalize_phone(phone)
    conversation = db.get(Conversation, phone)
    if conversation is None:
        conversation = Conversation(phone=phone, profile_name=profile_name or "", state="idle", state_payload={})
        db.add(conversation)
        db.commit()
        db.refresh(conversation)
    elif profile_name and not conversation.profile_name:
        conversation.profile_name = profile_name
        db.commit()
    return conversation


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
) -> Message:
    message = Message(
        phone=normalize_phone(phone),
        direction=direction,
        sender=sender,
        body=body,
        message_type=message_type,
        payload=payload or {},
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
    phone = normalize_phone(phone)
    if already_processed(db, wa_message_id):
        return []

    conversation = get_or_create_conversation(db, phone, profile_name)
    mapped_id = interactive_id or _choice_from_number(conversation, text)
    display = text or interactive_title or mapped_id or ""
    store_message(
        db,
        phone=phone,
        direction="inbound",
        sender="client",
        body=display,
        message_type="interactive" if mapped_id else "text",
        payload={"interactive_id": mapped_id, "text": text},
        wa_message_id=wa_message_id,
    )

    replies = handle_incoming(
        db,
        conversation,
        text=text,
        interactive_id=mapped_id,
        now=now,
    )
    _store_choices(conversation, replies)
    db.commit()

    transport = get_transport()
    settings = get_settings()
    stored: list[OutgoingMessage] = []
    for reply in replies:
        body = reply.as_plain_text() if settings.is_twilio_sandbox else reply.body
        store_message(
            db,
            phone=phone,
            direction="outbound",
            sender="bot",
            body=body,
            message_type=reply.kind,
            payload=reply.as_demo_dict(),
        )
        if deliver:
            transport.send(phone, reply)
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
    phone = normalize_phone(phone)
    conversation = get_or_create_conversation(db, phone)
    if not conversation.handover_active:
        conversation.handover_active = True
        conversation.state = "handover"
        db.commit()
    message = store_message(
        db,
        phone=phone,
        direction="outbound",
        sender="operator",
        body=text,
        message_type="text",
        payload={"kind": "text", "body": text},
    )
    if deliver:
        get_transport().send(phone, text_message(text))
    return message


def set_handover(db: Session, phone: str, active: bool) -> Conversation:
    conversation = get_or_create_conversation(db, phone)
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
            phone=conversation.phone,
            direction="outbound",
            sender="bot",
            body=reply.body,
            message_type="text",
            payload=reply.as_demo_dict(),
        )
        get_transport().send(conversation.phone, reply)
    return conversation
