from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session, joinedload

from app.config import get_settings
from app.database import get_db
from app.inbound import process_incoming, send_operator_message, set_handover
from app.models import Appointment, Conversation, Message, Service, WorkingHour
from app.calendar import CalendarError
from app.inbound import resolve_storage_key
from app.phones import normalize_phone
from app.privacy import display_code_for_hash, hash_phone, privacy_enabled, storage_key
from app.scheduling.booking import BookingError, cancel_appointment, create_appointment, reschedule_appointment
from app.scheduling.slots import available_slots
from app.schemas import (
    AppointmentCreate,
    AppointmentOut,
    ConversationOut,
    DemoInboundIn,
    DemoSessionOut,
    HandoverIn,
    MessageOut,
    OperatorMessageIn,
    ServiceIn,
    ServiceOut,
    SettingsOut,
    SlotOut,
    WorkingHourIn,
    WorkingHourOut,
)
from app.seed import seed_if_empty
from app.timeutils import combine_local, ensure_aware, format_time, now_local, tz

router = APIRouter(prefix="/api")


def _public_phone(item_phone: str, display_code: str) -> str:
    if privacy_enabled():
        return display_code or "Cliente"
    return item_phone


def _appointment_out(item: Appointment) -> AppointmentOut:
    display = item.display_code or item.client_name
    return AppointmentOut(
        id=item.id,
        phone=_public_phone(item.phone, display),
        client_name=display if privacy_enabled() else item.client_name,
        display_code=display,
        lookup_id=item.phone,
        google_event_id=item.google_event_id,
        service_id=item.service_id,
        service_name=item.service.name,
        duration_minutes=item.service.duration_minutes,
        start_at=ensure_aware(item.start_at),
        end_at=ensure_aware(item.end_at),
        status=item.status,
        notes="" if privacy_enabled() else item.notes,
    )


@router.get("/settings", response_model=SettingsOut)
def read_settings() -> SettingsOut:
    settings = get_settings()
    return SettingsOut(
        studio_name=settings.studio_name,
        timezone=settings.timezone,
        whatsapp_mode=settings.whatsapp_mode,
        booking_horizon_days=settings.booking_horizon_days,
        slot_step_minutes=settings.slot_step_minutes,
        privacy_minimal_db=settings.privacy_minimal_db,
        google_calendar_enabled=settings.google_calendar_enabled,
    )


@router.get("/services", response_model=list[ServiceOut])
def list_services(db: Session = Depends(get_db)) -> list[Service]:
    seed_if_empty(db)
    return db.query(Service).order_by(Service.id).all()


@router.post("/services", response_model=ServiceOut)
def create_service(payload: ServiceIn, db: Session = Depends(get_db)) -> Service:
    service = Service(**payload.model_dump())
    db.add(service)
    db.commit()
    db.refresh(service)
    return service


@router.patch("/services/{service_id}", response_model=ServiceOut)
def update_service(service_id: int, payload: ServiceIn, db: Session = Depends(get_db)) -> Service:
    service = db.get(Service, service_id)
    if service is None:
        raise HTTPException(status_code=404, detail="Servizio non trovato")
    for key, value in payload.model_dump().items():
        setattr(service, key, value)
    db.commit()
    db.refresh(service)
    return service


@router.get("/working-hours", response_model=list[WorkingHourOut])
def list_working_hours(db: Session = Depends(get_db)) -> list[WorkingHour]:
    seed_if_empty(db)
    return db.query(WorkingHour).order_by(WorkingHour.weekday, WorkingHour.start_time).all()


@router.put("/working-hours", response_model=list[WorkingHourOut])
def replace_working_hours(payload: list[WorkingHourIn], db: Session = Depends(get_db)) -> list[WorkingHour]:
    for item in payload:
        if item.end_time <= item.start_time:
            raise HTTPException(status_code=400, detail="L'orario di fine deve essere dopo l'inizio")
    db.query(WorkingHour).delete()
    for item in payload:
        db.add(WorkingHour(**item.model_dump()))
    db.commit()
    return db.query(WorkingHour).order_by(WorkingHour.weekday, WorkingHour.start_time).all()


@router.get("/slots", response_model=list[SlotOut])
def list_slots(
    service_id: int,
    day: date,
    exclude_appointment_id: int | None = None,
    db: Session = Depends(get_db),
) -> list[SlotOut]:
    service = db.get(Service, service_id)
    if service is None:
        raise HTTPException(status_code=404, detail="Servizio non trovato")
    try:
        slots = available_slots(db, service, day, exclude_appointment_id=exclude_appointment_id)
    except CalendarError as exc:
        raise HTTPException(status_code=503, detail=exc.message) from exc
    result = []
    for start in slots:
        end = start + timedelta(minutes=service.duration_minutes)
        result.append(SlotOut(start_at=start, end_at=end, label=format_time(start)))
    return result


@router.get("/appointments", response_model=list[AppointmentOut])
def list_appointments(
    phone: str | None = None,
    status: str | None = Query(default="confirmed"),
    day: date | None = None,
    db: Session = Depends(get_db),
) -> list[AppointmentOut]:
    query = db.query(Appointment).options(joinedload(Appointment.service))
    if phone:
        query = query.filter(Appointment.phone == storage_key(phone))
    if status:
        query = query.filter(Appointment.status == status)
    if day:
        start = combine_local(day, datetime.min.time())
        end = start + timedelta(days=1)
        query = query.filter(Appointment.start_at >= start, Appointment.start_at < end)
    rows = query.order_by(Appointment.start_at).all()
    return [_appointment_out(item) for item in rows]


@router.post("/appointments", response_model=AppointmentOut)
def create_appointment_api(payload: AppointmentCreate, db: Session = Depends(get_db)) -> AppointmentOut:
    try:
        appointment = create_appointment(
            db,
            phone=payload.phone,
            client_name=payload.client_name,
            service_id=payload.service_id,
            start_at=payload.start_at,
            notes=payload.notes,
        )
    except (BookingError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.refresh(appointment)
    appointment = db.query(Appointment).options(joinedload(Appointment.service)).filter_by(id=appointment.id).one()
    return _appointment_out(appointment)


@router.post("/appointments/{appointment_id}/cancel", response_model=AppointmentOut)
def cancel_appointment_api(appointment_id: int, db: Session = Depends(get_db)) -> AppointmentOut:
    try:
        cancel_appointment(db, appointment_id)
    except BookingError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    appointment = db.query(Appointment).options(joinedload(Appointment.service)).filter_by(id=appointment_id).one()
    return _appointment_out(appointment)


@router.post("/appointments/{appointment_id}/reschedule", response_model=AppointmentOut)
def reschedule_appointment_api(
    appointment_id: int,
    start_at: datetime,
    db: Session = Depends(get_db),
) -> AppointmentOut:
    try:
        reschedule_appointment(db, appointment_id, start_at)
    except BookingError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    appointment = db.query(Appointment).options(joinedload(Appointment.service)).filter_by(id=appointment_id).one()
    return _appointment_out(appointment)


@router.get("/conversations", response_model=list[ConversationOut])
def list_conversations(db: Session = Depends(get_db)) -> list[ConversationOut]:
    conversations = db.query(Conversation).order_by(Conversation.updated_at.desc()).all()
    result = []
    for item in conversations:
        last = (
            db.query(Message)
            .filter(Message.phone == item.phone)
            .order_by(Message.created_at.desc())
            .first()
        )
        result.append(
            ConversationOut(
                phone=_public_phone(item.phone, item.display_code),
                lookup_id=item.phone,
                display_code=item.display_code,
                profile_name="" if privacy_enabled() else item.profile_name,
                client_name=item.display_code if privacy_enabled() else item.client_name,
                state=item.state,
                handover_active=item.handover_active,
                updated_at=item.updated_at,
                last_message="" if privacy_enabled() else (last.body if last else ""),
            )
        )
    return result


@router.get("/conversations/{phone}/messages", response_model=list[MessageOut])
def conversation_messages(phone: str, db: Session = Depends(get_db)) -> list[Message]:
    try:
        key = resolve_storage_key(phone)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    rows = (
        db.query(Message)
        .filter(Message.phone == key)
        .order_by(Message.created_at, Message.id)
        .all()
    )
    if privacy_enabled():
        for row in rows:
            row.phone = ""
    return rows


@router.post("/conversations/{phone}/handover", response_model=ConversationOut)
def toggle_handover(phone: str, payload: HandoverIn, db: Session = Depends(get_db)) -> ConversationOut:
    try:
        conversation = set_handover(db, phone, payload.active)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ConversationOut(
        phone=_public_phone(conversation.phone, conversation.display_code),
        lookup_id=conversation.phone,
        display_code=conversation.display_code,
        profile_name="" if privacy_enabled() else conversation.profile_name,
        client_name=conversation.display_code if privacy_enabled() else conversation.client_name,
        state=conversation.state,
        handover_active=conversation.handover_active,
        updated_at=conversation.updated_at,
        last_message="",
    )


@router.post("/demo/inbound", response_model=list[MessageOut])
def demo_inbound(payload: DemoInboundIn, db: Session = Depends(get_db)) -> list[Message]:
    if not payload.text and not payload.interactive_id:
        raise HTTPException(status_code=400, detail="Invia un testo o una scelta interattiva")
    try:
        process_incoming(
            db,
            phone=payload.phone,
            text=payload.text or "",
            interactive_id=payload.interactive_id,
            interactive_title=payload.interactive_title,
            profile_name=payload.profile_name or "",
        )
        key = resolve_storage_key(payload.phone)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    rows = (
        db.query(Message)
        .filter(Message.phone == key)
        .order_by(Message.created_at, Message.id)
        .all()
    )
    if privacy_enabled():
        for row in rows:
            row.phone = ""
    return rows


@router.get("/demo/session/{phone}", response_model=DemoSessionOut)
def demo_session(phone: str, db: Session = Depends(get_db)) -> DemoSessionOut:
    try:
        key = resolve_storage_key(phone)
        digest = hash_phone(phone)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    conversation = db.get(Conversation, key)
    return DemoSessionOut(
        lookup_id=key,
        display_code=display_code_for_hash(digest),
        handover_active=bool(conversation.handover_active) if conversation else False,
        privacy_minimal_db=privacy_enabled(),
    )


@router.post("/demo/operator/{phone}", response_model=MessageOut)
def demo_operator(phone: str, payload: OperatorMessageIn, db: Session = Depends(get_db)) -> Message:
    try:
        return send_operator_message(db, phone, payload.text)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/agenda")
def agenda_snapshot(day: date | None = None, db: Session = Depends(get_db)) -> dict:
    seed_if_empty(db)
    day = day or now_local().date()
    start = combine_local(day, datetime.min.time())
    end = start + timedelta(days=1)
    appointments = (
        db.query(Appointment)
        .options(joinedload(Appointment.service))
        .filter(Appointment.start_at >= start, Appointment.start_at < end)
        .order_by(Appointment.start_at)
        .all()
    )
    services = db.query(Service).order_by(Service.id).all()
    hours = db.query(WorkingHour).order_by(WorkingHour.weekday, WorkingHour.start_time).all()
    return {
        "day": day.isoformat(),
        "timezone": str(tz()),
        "appointments": [_appointment_out(item).model_dump(mode="json") for item in appointments],
        "services": [ServiceOut.model_validate(item).model_dump() for item in services],
        "working_hours": [
            {
                "id": item.id,
                "weekday": item.weekday,
                "start_time": item.start_time.strftime("%H:%M"),
                "end_time": item.end_time.strftime("%H:%M"),
            }
            for item in hours
        ],
    }
