from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy.orm import Session, joinedload

from app.client_calendar import build_ics, calendar_links_enabled, parse_calendar_token
from app.database import get_db
from app.models import Appointment

router = APIRouter()


@router.get("/calendar/{token}.ics")
def download_appointment_ics(token: str, db: Session = Depends(get_db)) -> Response:
    if not calendar_links_enabled():
        raise HTTPException(status_code=404, detail="File calendario non disponibile.")
    appointment_id = parse_calendar_token(token)
    if appointment_id is None:
        raise HTTPException(status_code=404, detail="File calendario non disponibile.")
    appointment = (
        db.query(Appointment)
        .options(joinedload(Appointment.service))
        .filter(Appointment.id == appointment_id)
        .one_or_none()
    )
    if appointment is None or appointment.status != "confirmed":
        raise HTTPException(status_code=404, detail="File calendario non disponibile.")
    body = build_ics(appointment)
    filename = "appuntamento.ics"
    return Response(
        content=body,
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
