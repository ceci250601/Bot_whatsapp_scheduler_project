from __future__ import annotations

from datetime import date, datetime

from sqlalchemy.orm import Session

from app.client_calendar import with_calendar_links
from app.config import get_settings
from app.models import Appointment, Conversation, Service
from app.privacy import privacy_enabled, remember_session, session_for
from app.scheduling.booking import BookingError, cancel_appointment, create_appointment, greeting_name, reschedule_appointment
from app.scheduling.slots import available_days, available_slots, list_upcoming_appointments
from app.timeutils import ensure_aware, format_datetime, format_day, format_day_short, format_time, now_local
from app.whatsapp.types import OutgoingMessage, buttons_message, list_message, text_message

PAGE_SIZE = 9

MENU_WORDS = {"menu", "ciao", "inizio", "start", "buongiorno", "buonasera", "salve", "aiuto", "help"}
BOOK_WORDS = {"prenota", "prenotare", "prenotazione", "appuntamento"}
MINE_WORDS = {"appuntamenti", "miei", "agenda"}
CANCEL_WORDS = {"annulla", "annullare", "cancella", "cancellare", "disdici"}
MOVE_WORDS = {"sposta", "spostare", "rimanda", "rinvia"}
HANDOVER_WORDS = {"operatrice", "umano", "persona", "aiuto umano"}


def _payload(conversation: Conversation) -> dict:
    return dict(conversation.state_payload or {})


def _set_state(conversation: Conversation, state: str, payload: dict | None = None) -> None:
    previous = dict(conversation.state_payload or {})
    next_payload = dict(payload or {})
    if "_choices" in previous and "_choices" not in next_payload:
        next_payload["_choices"] = previous["_choices"]
    conversation.state = state
    conversation.state_payload = next_payload


def _active_services(db: Session) -> list[Service]:
    return db.query(Service).filter(Service.active.is_(True)).order_by(Service.id).all()


def _appointment_service_name(appointment: Appointment) -> str:
    if appointment.service is not None:
        return appointment.service.name
    return appointment.service_name or "Trattamento"


def _choice(text: str, interactive_id: str | None) -> str:
    if interactive_id:
        return interactive_id.strip()
    return (text or "").strip()


def _normalized(text: str) -> str:
    return (text or "").strip().lower()


def main_menu_message() -> OutgoingMessage:
    studio = get_settings().studio_name
    return list_message(
        f"Ciao! Sono l'assistente di {studio}.\nCome posso aiutarti?",
        [
            ("menu_book", "Prenota appuntamento", "Scegli servizio, giorno e orario"),
            ("menu_mine", "I miei appuntamenti", "Vedi le prenotazioni future"),
            ("menu_move", "Sposta appuntamento", "Cambia giorno o orario"),
            ("menu_cancel", "Annulla appuntamento", "Disdici una prenotazione"),
            ("menu_handover", "Parla con operatrice", "Ti risponde la riflessologa"),
        ],
        button="Apri menu",
        section_title="Menu",
        footer="Scrivi MENU in qualsiasi momento",
    )


def _service_menu(db: Session) -> OutgoingMessage:
    services = _active_services(db)
    if not services:
        return text_message("Al momento non ci sono servizi prenotabili. Riprova più tardi.")
    rows = [
        (
            f"service_{service.id}",
            service.short_name,
            f"{service.duration_minutes} min · {service.name}"[:72],
        )
        for service in services[:10]
    ]
    return list_message(
        "Quale trattamento vuoi prenotare?",
        rows,
        button="Servizi",
        section_title="Trattamenti",
    )


def _day_menu(
    db: Session,
    service: Service,
    *,
    offset: int,
    now: datetime,
    exclude_appointment_id: int | None = None,
    intro: str,
) -> tuple[OutgoingMessage, list[date]]:
    days = available_days(db, service, now=now, exclude_appointment_id=exclude_appointment_id)
    page = days[offset : offset + PAGE_SIZE]
    if not page:
        return text_message("Non ci sono giorni disponibili nelle prossime settimane."), days
    rows = [(f"day_{day.isoformat()}", format_day_short(day), format_day(day)[:72]) for day in page]
    if offset + PAGE_SIZE < len(days):
        rows.append(("day_more", "Altri giorni", "Mostra le date successive"))
    if offset > 0:
        rows.append(("day_prev", "Giorni precedenti", "Torna alle date precedenti"))
    return (
        list_message(intro, rows[:10], button="Giorni", section_title="Disponibilità"),
        days,
    )


def _time_menu(
    db: Session,
    service: Service,
    day: date,
    *,
    offset: int,
    now: datetime,
    exclude_appointment_id: int | None = None,
    intro: str,
) -> tuple[OutgoingMessage, list[datetime]]:
    slots = available_slots(db, service, day, now=now, exclude_appointment_id=exclude_appointment_id)
    page = slots[offset : offset + PAGE_SIZE]
    if not page:
        return text_message("Non ci sono orari liberi in questo giorno. Scegli un'altra data."), slots
    rows = [
        (f"time_{slot.strftime('%H:%M')}", format_time(slot), f"{service.duration_minutes} minuti")
        for slot in page
    ]
    if offset + PAGE_SIZE < len(slots):
        rows.append(("time_more", "Altri orari", "Mostra gli slot successivi"))
    if offset > 0:
        rows.append(("time_prev", "Orari precedenti", "Torna agli slot precedenti"))
    return (
        list_message(intro, rows[:10], button="Orari", section_title=format_day_short(day)),
        slots,
    )


def _appointment_rows(appointments: list[Appointment], prefix: str) -> list[tuple[str, str, str]]:
    rows = []
    for item in appointments[:10]:
        local_start = ensure_aware(item.start_at)
        title = format_day_short(local_start.date())
        description = f"{format_time(local_start)} · {_appointment_service_name(item)}"[:72]
        rows.append((f"{prefix}_{item.id}", title, description))
    return rows


def _parse_day_choice(choice: str, text: str) -> date | None:
    raw = choice[4:] if choice.startswith("day_") else text.strip()
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return None


def _parse_time_choice(choice: str, text: str) -> str | None:
    raw = choice[5:] if choice.startswith("time_") else text.strip()
    if len(raw) == 5 and raw[2] == ":":
        return raw
    return None


def _find_service_from_choice(db: Session, choice: str, text: str) -> Service | None:
    if choice.startswith("service_"):
        try:
            service_id = int(choice.split("_", 1)[1])
        except ValueError:
            return None
        service = db.get(Service, service_id)
        return service if service and service.active else None
    needle = _normalized(text)
    if not needle:
        return None
    for service in _active_services(db):
        if needle in {service.name.lower(), service.short_name.lower()} or needle in service.name.lower():
            return service
    return None


def handle_incoming(
    db: Session,
    conversation: Conversation,
    *,
    text: str = "",
    interactive_id: str | None = None,
    now: datetime | None = None,
) -> list[OutgoingMessage]:
    now = now or now_local()
    choice = _choice(text, interactive_id)
    lowered = _normalized(text if not interactive_id else "")

    if conversation.handover_active:
        return []

    if choice in {"menu_handover"} or lowered in HANDOVER_WORDS or "operatrice" in lowered:
        conversation.handover_active = True
        _set_state(conversation, "handover")
        db.commit()
        return [
            text_message(
                "Ho messo in pausa le risposte automatiche. L'operatrice ti risponderà "
                "personalmente in questa chat. Quando avrà terminato, il bot tornerà disponibile."
            )
        ]

    if choice in {"menu_home", "confirm_no"} or lowered in MENU_WORDS:
        _set_state(conversation, "idle")
        db.commit()
        return [main_menu_message()]

    if conversation.state == "idle" or not conversation.state:
        return _handle_idle(db, conversation, choice, lowered, now)

    handlers = {
        "booking_service": _handle_booking_service,
        "booking_day": _handle_booking_day,
        "booking_time": _handle_booking_time,
        "booking_name": _handle_booking_name,
        "booking_confirm": _handle_booking_confirm,
        "manage_list": _handle_manage_list,
        "move_pick": _handle_move_pick,
        "move_day": _handle_move_day,
        "move_time": _handle_move_time,
        "move_confirm": _handle_move_confirm,
        "cancel_pick": _handle_cancel_pick,
        "cancel_confirm": _handle_cancel_confirm,
    }
    handler = handlers.get(conversation.state)
    if handler is None:
        _set_state(conversation, "idle")
        db.commit()
        return [main_menu_message()]
    return handler(db, conversation, choice, text, interactive_id, now)


def _handle_idle(
    db: Session,
    conversation: Conversation,
    choice: str,
    lowered: str,
    now: datetime,
) -> list[OutgoingMessage]:
    if choice == "menu_book" or lowered in BOOK_WORDS:
        _set_state(conversation, "booking_service")
        db.commit()
        return [_service_menu(db)]
    if choice == "menu_mine" or lowered in MINE_WORDS:
        return _show_appointments(db, conversation, now, action="view")
    if choice == "menu_move" or lowered in MOVE_WORDS:
        return _show_appointments(db, conversation, now, action="move")
    if choice == "menu_cancel" or lowered in CANCEL_WORDS:
        return _show_appointments(db, conversation, now, action="cancel")
    _set_state(conversation, "idle")
    db.commit()
    return [text_message("Non ho capito. Scrivi MENU per vedere le opzioni.")]


def _show_appointments(
    db: Session,
    conversation: Conversation,
    now: datetime,
    *,
    action: str,
) -> list[OutgoingMessage]:
    appointments = list_upcoming_appointments(db, conversation.phone, now=now)
    if not appointments:
        _set_state(conversation, "idle")
        db.commit()
        return [
            text_message("Non hai appuntamenti in programma."),
            main_menu_message(),
        ]

    if action == "view":
        lines = ["Ecco i tuoi prossimi appuntamenti:"]
        for item in appointments:
            lines.append(f"• {_appointment_service_name(item)} — {format_datetime(item.start_at)}")
        _set_state(conversation, "idle")
        db.commit()
        return [
            text_message("\n".join(lines)),
            buttons_message(
                "Vuoi modificare qualcosa?",
                [
                    ("menu_move", "Sposta"),
                    ("menu_cancel", "Annulla"),
                    ("menu_home", "Menu"),
                ],
            ),
        ]

    prefix = "move" if action == "move" else "cancel"
    _set_state(conversation, "move_pick" if action == "move" else "cancel_pick")
    db.commit()
    prompt = "Quale appuntamento vuoi spostare?" if action == "move" else "Quale appuntamento vuoi annullare?"
    return [
        list_message(
            prompt,
            _appointment_rows(appointments, prefix),
            button="Appuntamenti",
            section_title="In programma",
        )
    ]


def _handle_booking_service(db, conversation, choice, text, interactive_id, now):
    service = _find_service_from_choice(db, choice, text)
    if service is None:
        return [_service_menu(db)]
    payload = {"service_id": service.id, "day_offset": 0, "time_offset": 0}
    _set_state(conversation, "booking_day", payload)
    db.commit()
    message, _days = _day_menu(
        db,
        service,
        offset=0,
        now=now,
        intro=f"Hai scelto {service.name} ({service.duration_minutes} min).\nQuale giorno preferisci?",
    )
    return [message]


def _handle_booking_day(db, conversation, choice, text, interactive_id, now):
    payload = _payload(conversation)
    service = db.get(Service, payload.get("service_id"))
    if service is None:
        _set_state(conversation, "booking_service")
        db.commit()
        return [_service_menu(db)]

    offset = int(payload.get("day_offset") or 0)
    if choice == "day_more":
        offset += PAGE_SIZE
        payload["day_offset"] = offset
        _set_state(conversation, "booking_day", payload)
        db.commit()
        message, _ = _day_menu(db, service, offset=offset, now=now, intro="Altri giorni disponibili:")
        return [message]
    if choice == "day_prev":
        offset = max(0, offset - PAGE_SIZE)
        payload["day_offset"] = offset
        _set_state(conversation, "booking_day", payload)
        db.commit()
        message, _ = _day_menu(db, service, offset=offset, now=now, intro="Giorni disponibili:")
        return [message]

    day = _parse_day_choice(choice, text)
    if day is None or not available_slots(db, service, day, now=now):
        message, _ = _day_menu(db, service, offset=offset, now=now, intro="Scegli un giorno disponibile:")
        return [message]

    payload["day"] = day.isoformat()
    payload["time_offset"] = 0
    _set_state(conversation, "booking_time", payload)
    db.commit()
    message, _ = _time_menu(
        db,
        service,
        day,
        offset=0,
        now=now,
        intro=f"{format_day(day).capitalize()}: quale orario preferisci?",
    )
    return [message]


def _handle_booking_time(db, conversation, choice, text, interactive_id, now):
    payload = _payload(conversation)
    service = db.get(Service, payload.get("service_id"))
    day_raw = payload.get("day")
    if service is None or not day_raw:
        _set_state(conversation, "booking_service")
        db.commit()
        return [_service_menu(db)]
    day = date.fromisoformat(day_raw)
    offset = int(payload.get("time_offset") or 0)

    if choice == "time_more":
        offset += PAGE_SIZE
        payload["time_offset"] = offset
        _set_state(conversation, "booking_time", payload)
        db.commit()
        message, _ = _time_menu(db, service, day, offset=offset, now=now, intro="Altri orari disponibili:")
        return [message]
    if choice == "time_prev":
        offset = max(0, offset - PAGE_SIZE)
        payload["time_offset"] = offset
        _set_state(conversation, "booking_time", payload)
        db.commit()
        message, _ = _time_menu(db, service, day, offset=offset, now=now, intro="Orari disponibili:")
        return [message]

    clock = _parse_time_choice(choice, text)
    slots = available_slots(db, service, day, now=now)
    match = next((slot for slot in slots if slot.strftime("%H:%M") == clock), None) if clock else None
    if match is None:
        message, _ = _time_menu(db, service, day, offset=offset, now=now, intro="Scegli un orario disponibile:")
        return [message]

    payload["time"] = clock
    payload["start_at"] = match.isoformat()
    _set_state(conversation, "booking_name", payload)
    db.commit()
    session = session_for(conversation.phone)
    suggested = "" if privacy_enabled() else (conversation.client_name or conversation.profile_name)
    if privacy_enabled():
        suggested = session.profile_name
    hint = f" Puoi scrivere «{suggested}» oppure un altro nome." if suggested else ""
    return [text_message(f"Perfetto, {format_datetime(match)}.\nCome ti chiami?{hint}")]


def _handle_booking_name(db, conversation, choice, text, interactive_id, now):
    payload = _payload(conversation)
    name = (text or "").strip()
    if interactive_id:
        name = ""
    if len(name) < 2:
        session = session_for(conversation.phone)
        suggested = session.profile_name if privacy_enabled() else (conversation.client_name or conversation.profile_name)
        if suggested and _normalized(text) in {"ok", "sì", "si", "va bene", suggested.lower()}:
            name = suggested
        else:
            return [text_message("Scrivi il tuo nome e cognome, per favore.")]
    session = session_for(conversation.phone)
    if session.phone:
        remember_session(session.phone, client_name=name)
    if privacy_enabled():
        conversation.client_name = conversation.display_code or conversation.client_name
    else:
        conversation.client_name = name
        payload["client_name"] = name
    service = db.get(Service, payload.get("service_id"))
    start_at = datetime.fromisoformat(payload["start_at"])
    _set_state(conversation, "booking_confirm", payload)
    db.commit()
    summary = (
        f"Riepilogo prenotazione:\n"
        f"• {service.name if service else 'Trattamento'}\n"
        f"• {format_datetime(start_at)}\n"
        f"• {name}\n\n"
        f"Confermi?"
    )
    return [buttons_message(summary, [("confirm_yes", "Conferma"), ("confirm_no", "Annulla")])]


def _handle_booking_confirm(db, conversation, choice, text, interactive_id, now):
    payload = _payload(conversation)
    accepted = choice == "confirm_yes" or _normalized(text) in {"sì", "si", "conferma", "ok", "confermo"}
    if not accepted:
        return [
            buttons_message(
                "Tocca Conferma per prenotare, oppure Annulla per tornare al menu.",
                [("confirm_yes", "Conferma"), ("confirm_no", "Annulla")],
            )
        ]
    try:
        appointment = create_appointment(
            db,
            phone=conversation.phone,
            client_name=payload.get("client_name") or session_for(conversation.phone).client_name or conversation.client_name,
            service_id=int(payload["service_id"]),
            start_at=datetime.fromisoformat(payload["start_at"]),
            now=now,
        )
    except BookingError as exc:
        _set_state(conversation, "booking_service")
        db.commit()
        return [text_message(exc.message), _service_menu(db)]

    _set_state(conversation, "idle")
    db.commit()
    return [
        text_message(
            with_calendar_links(
                f"Prenotazione confermata.\n"
                f"{_appointment_service_name(appointment)} — {format_datetime(appointment.start_at)}\n"
                f"A presto, {greeting_name(appointment)}!",
                appointment,
            )
        ),
        main_menu_message(),
    ]


def _handle_manage_list(db, conversation, choice, text, interactive_id, now):
    return _show_appointments(db, conversation, now, action="view")


def _appointment_from_choice(db: Session, conversation: Conversation, choice: str, prefix: str) -> Appointment | None:
    if not choice.startswith(f"{prefix}_"):
        return None
    try:
        appointment_id = int(choice.split("_", 1)[1])
    except ValueError:
        return None
    appointment = db.get(Appointment, appointment_id)
    if appointment is None or appointment.phone != conversation.phone or appointment.status != "confirmed":
        return None
    return appointment


def _handle_move_pick(db, conversation, choice, text, interactive_id, now):
    appointment = _appointment_from_choice(db, conversation, choice, "move")
    if appointment is None:
        return _show_appointments(db, conversation, now, action="move")
    if appointment.service is None:
        _set_state(conversation, "idle")
        db.commit()
        return [
            text_message("Questo trattamento non è più disponibile, quindi l'appuntamento non si può spostare."),
            main_menu_message(),
        ]
    payload = {
        "appointment_id": appointment.id,
        "service_id": appointment.service_id,
        "day_offset": 0,
        "time_offset": 0,
    }
    _set_state(conversation, "move_day", payload)
    db.commit()
    message, _ = _day_menu(
        db,
        appointment.service,
        offset=0,
        now=now,
        exclude_appointment_id=appointment.id,
        intro=f"Spostiamo {_appointment_service_name(appointment)} del {format_datetime(appointment.start_at)}.\nNuovo giorno?",
    )
    return [message]


def _handle_move_day(db, conversation, choice, text, interactive_id, now):
    payload = _payload(conversation)
    appointment = db.get(Appointment, payload.get("appointment_id"))
    if appointment is None:
        return _show_appointments(db, conversation, now, action="move")
    service = appointment.service
    if service is None:
        return _show_appointments(db, conversation, now, action="move")
    offset = int(payload.get("day_offset") or 0)
    if choice == "day_more":
        offset += PAGE_SIZE
        payload["day_offset"] = offset
        _set_state(conversation, "move_day", payload)
        db.commit()
        message, _ = _day_menu(
            db, service, offset=offset, now=now, exclude_appointment_id=appointment.id, intro="Altri giorni:"
        )
        return [message]
    if choice == "day_prev":
        offset = max(0, offset - PAGE_SIZE)
        payload["day_offset"] = offset
        _set_state(conversation, "move_day", payload)
        db.commit()
        message, _ = _day_menu(
            db, service, offset=offset, now=now, exclude_appointment_id=appointment.id, intro="Giorni disponibili:"
        )
        return [message]

    day = _parse_day_choice(choice, text)
    if day is None or not available_slots(db, service, day, now=now, exclude_appointment_id=appointment.id):
        message, _ = _day_menu(
            db,
            service,
            offset=offset,
            now=now,
            exclude_appointment_id=appointment.id,
            intro="Scegli un giorno disponibile:",
        )
        return [message]
    payload["day"] = day.isoformat()
    payload["time_offset"] = 0
    _set_state(conversation, "move_time", payload)
    db.commit()
    message, _ = _time_menu(
        db,
        service,
        day,
        offset=0,
        now=now,
        exclude_appointment_id=appointment.id,
        intro=f"{format_day(day).capitalize()}: nuovo orario?",
    )
    return [message]


def _handle_move_time(db, conversation, choice, text, interactive_id, now):
    payload = _payload(conversation)
    appointment = db.get(Appointment, payload.get("appointment_id"))
    day_raw = payload.get("day")
    if appointment is None or not day_raw:
        return _show_appointments(db, conversation, now, action="move")
    service = appointment.service
    if service is None:
        return _show_appointments(db, conversation, now, action="move")
    day = date.fromisoformat(day_raw)
    offset = int(payload.get("time_offset") or 0)
    if choice == "time_more":
        offset += PAGE_SIZE
        payload["time_offset"] = offset
        _set_state(conversation, "move_time", payload)
        db.commit()
        message, _ = _time_menu(
            db,
            service,
            day,
            offset=offset,
            now=now,
            exclude_appointment_id=appointment.id,
            intro="Altri orari:",
        )
        return [message]
    if choice == "time_prev":
        offset = max(0, offset - PAGE_SIZE)
        payload["time_offset"] = offset
        _set_state(conversation, "move_time", payload)
        db.commit()
        message, _ = _time_menu(
            db,
            service,
            day,
            offset=offset,
            now=now,
            exclude_appointment_id=appointment.id,
            intro="Orari disponibili:",
        )
        return [message]

    clock = _parse_time_choice(choice, text)
    slots = available_slots(db, service, day, now=now, exclude_appointment_id=appointment.id)
    match = next((slot for slot in slots if slot.strftime("%H:%M") == clock), None) if clock else None
    if match is None:
        message, _ = _time_menu(
            db,
            service,
            day,
            offset=offset,
            now=now,
            exclude_appointment_id=appointment.id,
            intro="Scegli un orario disponibile:",
        )
        return [message]
    payload["start_at"] = match.isoformat()
    _set_state(conversation, "move_confirm", payload)
    db.commit()
    return [
        buttons_message(
            f"Confermi lo spostamento a {format_datetime(match)}?",
            [("confirm_yes", "Conferma"), ("confirm_no", "Annulla")],
        )
    ]


def _handle_move_confirm(db, conversation, choice, text, interactive_id, now):
    payload = _payload(conversation)
    accepted = choice == "confirm_yes" or _normalized(text) in {"sì", "si", "conferma", "ok", "confermo"}
    if not accepted:
        return [
            buttons_message(
                "Tocca Conferma per spostare, oppure Annulla per tornare al menu.",
                [("confirm_yes", "Conferma"), ("confirm_no", "Annulla")],
            )
        ]
    try:
        appointment = reschedule_appointment(
            db,
            int(payload["appointment_id"]),
            datetime.fromisoformat(payload["start_at"]),
            phone=conversation.phone,
            now=now,
        )
    except BookingError as exc:
        _set_state(conversation, "idle")
        db.commit()
        return [text_message(exc.message), main_menu_message()]
    _set_state(conversation, "idle")
    db.commit()
    return [
        text_message(
            with_calendar_links(
                f"Appuntamento spostato a {format_datetime(appointment.start_at)}.",
                appointment,
            )
        ),
        main_menu_message(),
    ]


def _handle_cancel_pick(db, conversation, choice, text, interactive_id, now):
    appointment = _appointment_from_choice(db, conversation, choice, "cancel")
    if appointment is None:
        return _show_appointments(db, conversation, now, action="cancel")
    _set_state(conversation, "cancel_confirm", {"appointment_id": appointment.id})
    db.commit()
    return [
        buttons_message(
            f"Vuoi annullare {_appointment_service_name(appointment)} del {format_datetime(appointment.start_at)}?",
            [("confirm_yes", "Sì, annulla"), ("confirm_no", "No, torna al menu")],
        )
    ]


def _handle_cancel_confirm(db, conversation, choice, text, interactive_id, now):
    payload = _payload(conversation)
    accepted = choice == "confirm_yes" or _normalized(text) in {"sì", "si", "conferma", "ok", "annulla"}
    if not accepted:
        return [
            buttons_message(
                "Tocca «Sì, annulla» per disdire, oppure torna al menu.",
                [("confirm_yes", "Sì, annulla"), ("confirm_no", "No, torna al menu")],
            )
        ]
    try:
        appointment = cancel_appointment(db, int(payload["appointment_id"]), phone=conversation.phone)
    except BookingError as exc:
        _set_state(conversation, "idle")
        db.commit()
        return [text_message(exc.message), main_menu_message()]
    _set_state(conversation, "idle")
    db.commit()
    return [
        text_message(
            f"Appuntamento annullato: {_appointment_service_name(appointment)} del {format_datetime(appointment.start_at)}."
        ),
        main_menu_message(),
    ]
