from calendar import monthrange
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.api.auth import get_current_user
from app.config import get_settings
from app.database import get_db
from app.demo_contacts import normalize_demo_phone, resolve_demo_contact
from app.insecure_defaults import insecure_defaults_active
from app.inbound import process_incoming, send_operator_message, set_handover
from app.models import Appointment, Conversation, Message, ReminderLog, Service, WorkingHour
from app.calendar import CalendarError
from app.calendar.names import live_name_for_appointment, live_names_by_event_id
from app.inbound import resolve_storage_key
from app.phones import normalize_italian_mobile
from app.privacy import display_code_for_hash, hash_phone, privacy_enabled, storage_key
from app.reminder_scheduler import reminder_api_status
from app.reminders import ForcedReminderError, run_due_reminders, send_forced_reminder
from app.scheduling.availability import as_local, day_availability
from app.scheduling.booking import (
    BookingError,
    cancel_appointment,
    create_appointment,
    delete_appointment,
    reschedule_appointment,
    update_staff_appointment,
)
from app.scheduling.slots import available_slots
from app.schemas import (
    AppointmentCreate,
    AppointmentOut,
    AppointmentUpdate,
    AvailabilityCheckOut,
    AvailabilityOut,
    ConversationOut,
    DemoContactOut,
    DemoInboundIn,
    DemoSessionOut,
    FreeIntervalOut,
    HandoverIn,
    MessageOut,
    OccupiedIntervalOut,
    OperatorMessageIn,
    ReminderLogOut,
    ReminderRunOut,
    ReminderSendOut,
    ServiceIn,
    ServiceOut,
    SettingsOut,
    SlotOut,
    WorkingHourIn,
    WorkingHourOut,
    WorkingWindowOut,
)
from app.seed import seed_if_empty
from app.timeutils import combine_local, ensure_aware, format_time, now_local, tz
from app.twilio_delivery import refresh_pending_twilio_logs

router = APIRouter(prefix="/api", dependencies=[Depends(get_current_user)])


def _public_phone(item_phone: str, display_code: str) -> str:
    if privacy_enabled():
        return display_code or "Cliente"
    return item_phone


def _parse_month(value: str) -> tuple[date, date]:
    try:
        year_str, month_str = value.split("-", 1)
        year = int(year_str)
        month = int(month_str)
        start = date(year, month, 1)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Il mese deve essere nel formato AAAA-MM") from exc
    last_day = monthrange(year, month)[1]
    return start, date(year, month, last_day)


def _appointment_service_label(item: Appointment) -> tuple[str, int]:
    if item.service is not None:
        return item.service.name, item.service.duration_minutes
    return item.service_name or "Servizio eliminato", 0


def _logs_by_appointment(db: Session, appointment_ids: list[int]) -> dict[int, list[ReminderLog]]:
    grouped: dict[int, list[ReminderLog]] = {item_id: [] for item_id in appointment_ids}
    if not appointment_ids:
        return grouped
    rows = (
        db.query(ReminderLog)
        .filter(ReminderLog.appointment_id.in_(appointment_ids))
        .order_by(ReminderLog.attempted_at, ReminderLog.id)
        .all()
    )
    for row in rows:
        grouped.setdefault(row.appointment_id, []).append(row)
    return grouped


def _appointment_out(
    item: Appointment,
    live_name: str = "",
    logs: list[ReminderLog] | None = None,
) -> AppointmentOut:
    display = item.display_code or item.client_name
    service_name, duration_minutes = _appointment_service_label(item)
    if privacy_enabled():
        client_name = live_name or display
    else:
        client_name = item.client_name
    reminder = reminder_api_status(item)
    return AppointmentOut(
        id=item.id,
        phone=_public_phone(item.phone, display),
        client_name=client_name,
        display_code=display,
        lookup_id=item.phone,
        google_event_id=item.google_event_id,
        service_id=item.service_id,
        service_name=service_name,
        duration_minutes=duration_minutes,
        start_at=ensure_aware(item.start_at),
        end_at=ensure_aware(item.end_at),
        status=item.status,
        notes="" if privacy_enabled() else item.notes,
        reminder_sent_at=ensure_aware(item.reminder_sent_at) if item.reminder_sent_at else None,
        reminder_trigger_at=reminder["reminder_trigger_at"],
        reminder_scheduled_at=reminder["reminder_scheduled_at"],
        reminder_retry_at=reminder["reminder_retry_at"],
        reminder_status=str(reminder["reminder_status"] or ""),
        reminder_logs=[ReminderLogOut.model_validate(entry) for entry in (logs or [])],
    )


def _range_bounds(
    *,
    day: date | None,
    from_day: date | None,
    to_day: date | None,
    month: str | None,
) -> tuple[datetime | None, datetime | None]:
    if month:
        from_day, to_day = _parse_month(month)
    elif day:
        from_day = day
        to_day = day
    start = combine_local(from_day, datetime.min.time()) if from_day else None
    end = combine_local(to_day, datetime.min.time()) + timedelta(days=1) if to_day else None
    if start and end and end <= start:
        raise HTTPException(status_code=400, detail="L'intervallo di date non è valido")
    return start, end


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
        reminders_enabled=settings.reminders_enabled,
        reminder_hours_before=settings.reminder_hours_before,
        demo_contact_name=settings.demo_contact_name,
        demo_contact_phone=normalize_demo_phone(settings.demo_contact_phone),
        insecure_defaults=insecure_defaults_active(),
    )


@router.get("/services", response_model=list[ServiceOut])
def list_services(db: Session = Depends(get_db)) -> list[Service]:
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


@router.delete("/services/{service_id}", status_code=204)
def delete_service(service_id: int, db: Session = Depends(get_db)) -> Response:
    service = db.get(Service, service_id)
    if service is None:
        raise HTTPException(status_code=404, detail="Servizio non trovato")

    now = now_local()
    future_confirmed = (
        db.query(Appointment)
        .filter(
            Appointment.service_id == service.id,
            Appointment.status == "confirmed",
            Appointment.start_at >= now,
        )
        .count()
    )
    if future_confirmed:
        raise HTTPException(
            status_code=409,
            detail=(
                "Impossibile eliminare il servizio: ci sono appuntamenti confermati futuri. "
                "Annullali oppure disattiva il servizio. L'eliminazione è definitiva."
            ),
        )

    linked = db.query(Appointment).filter(Appointment.service_id == service.id).all()
    for appointment in linked:
        if not appointment.service_name:
            appointment.service_name = service.name
        appointment.service_id = None

    try:
        db.delete(service)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail=(
                "Impossibile eliminare il servizio perché è ancora collegato ad appuntamenti. "
                "Disattivalo oppure annulla gli appuntamenti futuri."
            ),
        ) from exc
    return Response(status_code=204)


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


def _occupied_out(item) -> OccupiedIntervalOut:
    return OccupiedIntervalOut(
        start_at=item.start,
        end_at=item.end,
        label=item.label,
        kind=item.kind,
        appointment_id=item.appointment_id,
    )


@router.get("/availability", response_model=AvailabilityOut)
def read_availability(
    service_id: int,
    day: date,
    start_at: datetime | None = None,
    exclude_appointment_id: int | None = None,
    db: Session = Depends(get_db),
) -> AvailabilityOut:
    service = db.get(Service, service_id)
    if service is None:
        raise HTTPException(status_code=404, detail="Servizio non trovato")
    try:
        payload = day_availability(
            db,
            service,
            day,
            start_at=as_local(start_at) if start_at is not None else None,
            exclude_appointment_id=exclude_appointment_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except CalendarError as exc:
        raise HTTPException(status_code=503, detail=exc.message) from exc

    check = payload["check"]
    return AvailabilityOut(
        day=day.isoformat(),
        service_id=service.id,
        duration_minutes=service.duration_minutes,
        working_hours=[WorkingWindowOut(start=item["start"], end=item["end"]) for item in payload["working_hours"]],
        occupied=[_occupied_out(item) for item in payload["occupied"]],
        free=[
            FreeIntervalOut(
                start_at=item.start,
                end_at=item.end,
                label=f"{format_time(item.start)}–{format_time(item.end)}",
                fits_duration=item.fits_duration,
            )
            for item in payload["free"]
        ],
        check=(
            AvailabilityCheckOut(
                start_at=check.start_at,
                end_at=check.end_at,
                available=check.available,
                outside_hours=check.outside_hours,
                in_past=check.in_past,
                message=check.message,
                warnings=check.warnings,
                conflicts=[_occupied_out(item) for item in check.conflicts],
            )
            if check is not None
            else None
        ),
    )


@router.get("/appointments", response_model=list[AppointmentOut])
def list_appointments(
    phone: str | None = None,
    status: str | None = Query(default="confirmed"),
    day: date | None = None,
    from_day: date | None = None,
    to_day: date | None = None,
    month: str | None = Query(default=None, description="Mese nel formato AAAA-MM"),
    db: Session = Depends(get_db),
) -> list[AppointmentOut]:
    query = db.query(Appointment).options(joinedload(Appointment.service))
    if phone:
        query = query.filter(Appointment.phone == storage_key(phone))
    if status:
        query = query.filter(Appointment.status == status)
    start, end = _range_bounds(day=day, from_day=from_day, to_day=to_day, month=month)
    if start:
        query = query.filter(Appointment.start_at >= start)
    if end:
        query = query.filter(Appointment.start_at < end)
    rows = query.order_by(Appointment.start_at).all()
    refresh_pending_twilio_logs(db)
    live_names = live_names_by_event_id(rows, range_start=start, range_end=end)
    logs = _logs_by_appointment(db, [item.id for item in rows])
    return [
        _appointment_out(item, live_name_for_appointment(item, live_names), logs.get(item.id, []))
        for item in rows
    ]


@router.post("/appointments", response_model=AppointmentOut)
def create_appointment_api(payload: AppointmentCreate, db: Session = Depends(get_db)) -> AppointmentOut:
    try:
        phone = normalize_italian_mobile(payload.phone)
        appointment = create_appointment(
            db,
            phone=phone,
            client_name=payload.client_name,
            service_id=payload.service_id,
            start_at=as_local(payload.start_at),
            notes=payload.notes,
            staff=True,
        )
    except (BookingError, ValueError) as exc:
        message = str(exc)
        status = 409 if "occupato" in message.lower() or "sovrappone" in message.lower() else 400
        raise HTTPException(status_code=status, detail=message) from exc
    db.refresh(appointment)
    return _appointment_response(db, appointment.id)


def _appointment_response(db: Session, appointment_id: int) -> AppointmentOut:
    appointment = db.query(Appointment).options(joinedload(Appointment.service)).filter_by(id=appointment_id).one()
    live_names = live_names_by_event_id([appointment])
    logs = _logs_by_appointment(db, [appointment.id]).get(appointment.id, [])
    return _appointment_out(appointment, live_name_for_appointment(appointment, live_names), logs)


def _booking_http_error(exc: BookingError | ValueError) -> HTTPException:
    message = str(exc)
    lowered = message.lower()
    status = 409 if "occupato" in lowered or "sovrappone" in lowered else 400
    if "non trovato" in lowered:
        status = 404
    return HTTPException(status_code=status, detail=message)


@router.patch("/appointments/{appointment_id}", response_model=AppointmentOut)
def update_appointment_api(
    appointment_id: int,
    payload: AppointmentUpdate,
    db: Session = Depends(get_db),
) -> AppointmentOut:
    try:
        update_staff_appointment(
            db,
            appointment_id,
            phone=payload.phone,
            client_name=payload.client_name,
            service_id=payload.service_id,
            start_at=as_local(payload.start_at) if payload.start_at is not None else None,
            notes=payload.notes,
        )
    except (BookingError, ValueError) as exc:
        raise _booking_http_error(exc) from exc
    return _appointment_response(db, appointment_id)


@router.get("/appointments/{appointment_id}/reminders", response_model=list[ReminderLogOut])
def list_appointment_reminders(appointment_id: int, db: Session = Depends(get_db)) -> list[ReminderLog]:
    appointment = db.get(Appointment, appointment_id)
    if appointment is None:
        raise HTTPException(status_code=404, detail="Appuntamento non trovato.")
    refresh_pending_twilio_logs(db)
    return _logs_by_appointment(db, [appointment_id]).get(appointment_id, [])


@router.post("/appointments/{appointment_id}/reminder", response_model=ReminderSendOut)
def send_appointment_reminder(appointment_id: int, db: Session = Depends(get_db)) -> ReminderSendOut:
    try:
        _appointment, log = send_forced_reminder(db, appointment_id)
    except ForcedReminderError as exc:
        status = 404 if "non trovato" in exc.message.lower() else 400
        raise HTTPException(status_code=status, detail=exc.message) from exc
    appointment_out = _appointment_response(db, appointment_id)
    log_out = ReminderLogOut.model_validate(log)
    if log.outcome == "inviato":
        message = "Promemoria WhatsApp inviato adesso."
    else:
        detail = f": {log.error_detail}" if log.error_detail else ""
        message = f"Invio del promemoria non riuscito{detail}."
    return ReminderSendOut(appointment=appointment_out, log=log_out, message=message)


@router.delete("/appointments/{appointment_id}", status_code=204)
def delete_appointment_api(appointment_id: int, db: Session = Depends(get_db)) -> Response:
    try:
        delete_appointment(db, appointment_id)
    except BookingError as exc:
        raise _booking_http_error(exc) from exc
    return Response(status_code=204)


@router.post("/appointments/{appointment_id}/cancel", response_model=AppointmentOut)
def cancel_appointment_api(appointment_id: int, db: Session = Depends(get_db)) -> AppointmentOut:
    try:
        cancel_appointment(db, appointment_id)
    except BookingError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    appointment = db.query(Appointment).options(joinedload(Appointment.service)).filter_by(id=appointment_id).one()
    live_names = live_names_by_event_id([appointment])
    return _appointment_out(appointment, live_name_for_appointment(appointment, live_names))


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
    live_names = live_names_by_event_id([appointment])
    return _appointment_out(appointment, live_name_for_appointment(appointment, live_names))


@router.get("/conversations", response_model=list[ConversationOut])
def list_conversations(db: Session = Depends(get_db)) -> list[ConversationOut]:
    conversations = db.query(Conversation).order_by(Conversation.updated_at.desc()).all()
    phones = [item.phone for item in conversations]
    linked = []
    if phones:
        linked = (
            db.query(Appointment)
            .filter(Appointment.phone.in_(phones), Appointment.google_event_id.isnot(None))
            .order_by(Appointment.start_at.desc())
            .all()
        )
    live_names = live_names_by_event_id(linked)
    names_by_phone: dict[str, str] = {}
    for appointment in linked:
        live = live_name_for_appointment(appointment, live_names)
        if live and appointment.phone not in names_by_phone:
            names_by_phone[appointment.phone] = live
    result = []
    for item in conversations:
        last = (
            db.query(Message)
            .filter(Message.phone == item.phone)
            .order_by(Message.created_at.desc())
            .first()
        )
        live_name = names_by_phone.get(item.phone, "")
        if privacy_enabled():
            client_name = live_name or item.display_code
            profile_name = live_name
        else:
            client_name = item.client_name or item.profile_name
            profile_name = item.profile_name
        result.append(
            ConversationOut(
                phone=_public_phone(item.phone, item.display_code),
                lookup_id=item.phone,
                display_code=item.display_code,
                profile_name=profile_name,
                client_name=client_name,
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


@router.delete("/conversations/{phone}/messages", status_code=204)
def clear_conversation_messages(phone: str, db: Session = Depends(get_db)) -> None:
    try:
        key = resolve_storage_key(phone)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.query(Message).filter(Message.phone == key).delete()
    db.commit()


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
        client_name=(
            conversation.display_code
            if privacy_enabled()
            else (conversation.client_name or conversation.profile_name)
        ),
        state=conversation.state,
        handover_active=conversation.handover_active,
        updated_at=conversation.updated_at,
        last_message="",
    )


@router.get("/demo/contact", response_model=DemoContactOut)
def demo_contact(phone: str, db: Session = Depends(get_db)) -> DemoContactOut:
    resolved = resolve_demo_contact(db, phone)
    if not resolved["phone"]:
        raise HTTPException(status_code=400, detail="Numero di telefono non valido")
    return DemoContactOut(**resolved)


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
            deliver=False,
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
        return send_operator_message(db, phone, payload.text, deliver=False)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/reminders/run", response_model=ReminderRunOut)
def run_reminders_api(
    include_tomorrow: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> ReminderRunOut:
    result = run_due_reminders(db, include_tomorrow=include_tomorrow)
    return ReminderRunOut(**result.as_dict())


@router.get("/agenda")
def agenda_snapshot(
    day: date | None = None,
    month: str | None = Query(default=None, description="Mese nel formato AAAA-MM"),
    db: Session = Depends(get_db),
) -> dict:
    seed_if_empty(db)
    if month:
        from_day, to_day = _parse_month(month)
        start = combine_local(from_day, datetime.min.time())
        end = combine_local(to_day, datetime.min.time()) + timedelta(days=1)
        period = {"month": month, "from_day": from_day.isoformat(), "to_day": to_day.isoformat()}
    else:
        day = day or now_local().date()
        start = combine_local(day, datetime.min.time())
        end = start + timedelta(days=1)
        period = {"day": day.isoformat()}
    appointments = (
        db.query(Appointment)
        .options(joinedload(Appointment.service))
        .filter(Appointment.start_at >= start, Appointment.start_at < end)
        .order_by(Appointment.start_at)
        .all()
    )
    live_names = live_names_by_event_id(appointments, range_start=start, range_end=end)
    services = db.query(Service).order_by(Service.id).all()
    hours = db.query(WorkingHour).order_by(WorkingHour.weekday, WorkingHour.start_time).all()
    return {
        **period,
        "timezone": str(tz()),
        "appointments": [
            _appointment_out(item, live_name_for_appointment(item, live_names)).model_dump(mode="json")
            for item in appointments
        ],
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
