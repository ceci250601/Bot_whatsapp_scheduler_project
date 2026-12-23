import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.inbound import process_incoming
from app.security import verify_meta_signature

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/webhook")
def verify_webhook(
    hub_mode: str | None = Query(default=None, alias="hub.mode"),
    hub_verify_token: str | None = Query(default=None, alias="hub.verify_token"),
    hub_challenge: str | None = Query(default=None, alias="hub.challenge"),
) -> Response:
    settings = get_settings()
    if hub_mode == "subscribe" and hub_verify_token == settings.meta_verify_token and hub_challenge is not None:
        return Response(content=hub_challenge, media_type="text/plain")
    raise HTTPException(status_code=403, detail="Verifica webhook non riuscita")


def _extract_interactive(message: dict[str, Any]) -> tuple[str | None, str | None, str]:
    interactive = message.get("interactive") or {}
    kind = interactive.get("type")
    if kind == "button_reply":
        reply = interactive.get("button_reply") or {}
        return reply.get("id"), reply.get("title"), reply.get("title") or ""
    if kind == "list_reply":
        reply = interactive.get("list_reply") or {}
        title = reply.get("title") or ""
        return reply.get("id"), title, title
    text = ((message.get("text") or {}).get("body")) or ""
    return None, None, text


@router.post("/webhook")
async def receive_webhook(request: Request, db: Session = Depends(get_db)) -> dict[str, str]:
    settings = get_settings()
    raw = await request.body()
    signature = request.headers.get("X-Hub-Signature-256")
    if settings.meta_app_secret and not verify_meta_signature(settings.meta_app_secret, raw, signature):
        raise HTTPException(status_code=403, detail="Firma webhook non valida")

    try:
        payload = await request.json()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail="Payload JSON non valido") from exc

    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            value = change.get("value") or {}
            contacts = {item.get("wa_id"): item for item in value.get("contacts") or []}
            for message in value.get("messages") or []:
                phone = message.get("from")
                if not phone:
                    continue
                interactive_id, interactive_title, text = _extract_interactive(message)
                profile = ((contacts.get(phone) or {}).get("profile") or {}).get("name") or ""
                try:
                    process_incoming(
                        db,
                        phone=phone,
                        text=text,
                        interactive_id=interactive_id,
                        interactive_title=interactive_title,
                        profile_name=profile,
                        wa_message_id=message.get("id"),
                    )
                except Exception:  # noqa: BLE001
                    logger.exception("Errore nella gestione del messaggio WhatsApp")
    return {"status": "ok"}
