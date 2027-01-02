import logging
from xml.sax.saxutils import escape

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.database import get_db
from app.inbound import process_incoming
from app.phones import normalize_phone
from app.security import verify_twilio_signature
from app.twilio_delivery import apply_delivery_update, status_callback_url
from app.whatsapp.factory import get_transport
from app.whatsapp.types import text_message

logger = logging.getLogger(__name__)
router = APIRouter()

JOIN_REPLY = "Sandbox collegata. Scrivi CIAO per aprire il menu prenotazioni dello studio."
ERROR_REPLY = "Si è verificato un errore. Riprova tra poco oppure scrivi MENU."


def twiml_response(messages: list[str]) -> Response:
    parts = ["<?xml version=\"1.0\" encoding=\"UTF-8\"?>", "<Response>"]
    for body in messages:
        parts.append(f"<Message>{escape(body)}</Message>")
    parts.append("</Response>")
    return Response(content="".join(parts), media_type="application/xml")


def _public_url(request: Request) -> str:
    settings = get_settings()
    if settings.twilio_webhook_url:
        return settings.twilio_webhook_url
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    return f"{proto}://{host}{request.url.path}"


def _use_rest_delivery(settings: Settings) -> bool:
    return (
        settings.whatsapp_mode == "twilio_sandbox"
        and bool(settings.twilio_account_sid)
        and bool(settings.twilio_auth_token)
    )


def _send_rest_text(phone: str, body: str) -> None:
    get_transport().send(phone, text_message(body))


@router.post("/webhook/twilio")
async def twilio_webhook(request: Request, db: Session = Depends(get_db)) -> Response:
    settings = get_settings()
    form = await request.form()
    params = {key: str(value) for key, value in form.items()}

    signature = request.headers.get("X-Twilio-Signature")
    if settings.twilio_auth_token:
        valid = verify_twilio_signature(
            settings.twilio_auth_token,
            _public_url(request),
            params,
            signature,
        )
        if not valid and not settings.twilio_webhook_url:
            valid = verify_twilio_signature(
                settings.twilio_auth_token,
                str(request.url),
                params,
                signature,
            )
        if not valid:
            raise HTTPException(status_code=403, detail="Firma Twilio non valida")

    sender = params.get("From") or ""
    body = (params.get("Body") or "").strip()
    profile_name = params.get("ProfileName") or ""
    message_sid = params.get("MessageSid") or params.get("SmsSid")
    use_rest_delivery = _use_rest_delivery(settings)

    if not sender:
        return twiml_response([])

    try:
        phone = normalize_phone(sender)
    except ValueError:
        logger.warning("Numero Twilio non valido")
        return twiml_response([])

    if body.lower().startswith("join "):
        if use_rest_delivery:
            try:
                _send_rest_text(phone, JOIN_REPLY)
            except Exception:  # noqa: BLE001
                logger.exception("Errore di invio REST Twilio per la conferma join")
            return twiml_response([])
        return twiml_response([JOIN_REPLY])

    try:
        replies = process_incoming(
            db,
            phone=phone,
            text=body,
            profile_name=profile_name,
            wa_message_id=message_sid,
            deliver=use_rest_delivery,
        )
    except Exception:  # noqa: BLE001
        if use_rest_delivery:
            logger.exception("Errore di invio REST Twilio nella gestione del messaggio")
            try:
                _send_rest_text(phone, ERROR_REPLY)
            except Exception:  # noqa: BLE001
                logger.exception("Errore di invio REST Twilio del messaggio di errore")
            return twiml_response([])
        logger.exception("Errore nella gestione del messaggio Twilio")
        return twiml_response([ERROR_REPLY])

    if use_rest_delivery:
        return twiml_response([])
    return twiml_response([reply.as_plain_text() for reply in replies])


def _status_public_url(request: Request) -> str:
    configured = status_callback_url()
    if configured:
        return configured
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    return f"{proto}://{host}{request.url.path}"


@router.post("/webhook/twilio/status")
async def twilio_status_webhook(request: Request, db: Session = Depends(get_db)) -> Response:
    settings = get_settings()
    form = await request.form()
    params = {key: str(value) for key, value in form.items()}
    signature = request.headers.get("X-Twilio-Signature")
    if settings.twilio_auth_token:
        valid = verify_twilio_signature(
            settings.twilio_auth_token,
            _status_public_url(request),
            params,
            signature,
        )
        if not valid and not status_callback_url():
            valid = verify_twilio_signature(
                settings.twilio_auth_token,
                str(request.url),
                params,
                signature,
            )
        if not valid:
            raise HTTPException(status_code=403, detail="Firma Twilio non valida")

    apply_delivery_update(
        db,
        message_sid=params.get("MessageSid") or params.get("SmsSid") or "",
        status=params.get("MessageStatus") or params.get("SmsStatus") or "",
        error_code=params.get("ErrorCode") or "",
        error_message=params.get("ErrorMessage") or "",
    )
    return Response(status_code=204)
