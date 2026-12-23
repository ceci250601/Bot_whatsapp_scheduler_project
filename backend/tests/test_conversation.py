from datetime import datetime

from app.inbound import process_incoming, set_handover
from app.models import Appointment, Conversation
from app.scheduling.slots import available_slots
from app.timeutils import ensure_aware
from tests.conftest import FROZEN_NOW, ROME


PHONE = "393334445566"


def send(db, text="", interactive_id=None, now=FROZEN_NOW):
    return process_incoming(
        db,
        phone=PHONE,
        text=text,
        interactive_id=interactive_id,
        profile_name="Cliente Demo",
        now=now,
        deliver=False,
    )


def test_greeting_shows_italian_menu(db):
    replies = send(db, "ciao")
    assert replies
    assert "riflessologia" in replies[0].body.lower() or "assistente" in replies[0].body.lower()
    assert replies[0].kind == "list"


def test_full_booking_flow(db, plantare):
    send(db, interactive_id="menu_book")
    send(db, interactive_id=f"service_{plantare.id}")
    day = FROZEN_NOW.date().isoformat()
    send(db, interactive_id=f"day_{day}")
    slots = available_slots(db, plantare, FROZEN_NOW.date(), now=FROZEN_NOW)
    clock = slots[0].strftime("%H:%M")
    send(db, interactive_id=f"time_{clock}")
    send(db, "Francesca Neri")
    replies = send(db, interactive_id="confirm_yes")
    assert any("confermata" in reply.body.lower() for reply in replies)
    appointment = db.query(Appointment).filter(Appointment.phone == PHONE).one()
    assert appointment.client_name == "Francesca Neri"
    assert appointment.service_id == plantare.id
    assert appointment.status == "confirmed"


def test_view_reschedule_and_cancel_by_phone(db, plantare):
    start = datetime(2026, 12, 24, 9, 0, tzinfo=ROME)
    from tests.conftest import make_appointment

    appointment = make_appointment(db, plantare, start, phone=PHONE)

    replies = send(db, interactive_id="menu_mine")
    assert any("prossimi appuntamenti" in reply.body.lower() for reply in replies)

    send(db, interactive_id="menu_move")
    send(db, interactive_id=f"move_{appointment.id}")
    send(db, interactive_id="day_2026-12-24")
    send(db, interactive_id="time_11:00")
    moved = send(db, interactive_id="confirm_yes")
    assert any("spostato" in reply.body.lower() for reply in moved)
    db.refresh(appointment)
    assert ensure_aware(appointment.start_at).hour == 11

    send(db, interactive_id="menu_cancel")
    send(db, interactive_id=f"cancel_{appointment.id}")
    cancelled = send(db, interactive_id="confirm_yes")
    assert any("annullato" in reply.body.lower() for reply in cancelled)
    db.refresh(appointment)
    assert appointment.status == "cancelled"


def test_handover_pauses_bot_and_resume_restores_menu(db):
    replies = send(db, interactive_id="menu_handover")
    assert any("operatrice" in reply.body.lower() for reply in replies)
    conversation = db.get(Conversation, PHONE)
    assert conversation.handover_active is True

    silent = send(db, "Ho una domanda sul trattamento")
    assert silent == []

    set_handover(db, PHONE, False)
    conversation = db.get(Conversation, PHONE)
    assert conversation.handover_active is False
    resumed = send(db, "menu")
    assert resumed
    assert resumed[0].kind == "list"
