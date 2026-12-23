from datetime import datetime

import pytest

from app.scheduling.booking import BookingError, cancel_appointment, create_appointment, reschedule_appointment
from app.scheduling.slots import available_slots, list_upcoming_appointments
from app.timeutils import ensure_aware
from tests.conftest import FROZEN_NOW, ROME, make_appointment


def test_create_appointment_persists_end_time(db, plantare):
    start = datetime(2026, 12, 23, 9, 0, tzinfo=ROME)
    appointment = create_appointment(
        db,
        phone="3331110000",
        client_name="Luca Bianchi",
        service_id=plantare.id,
        start_at=start,
        now=FROZEN_NOW,
    )
    assert appointment.phone == "393331110000"
    assert ensure_aware(appointment.end_at) == datetime(2026, 12, 23, 9, 50, tzinfo=ROME)
    assert appointment.status == "confirmed"


def test_double_booking_is_rejected(db, plantare):
    start = datetime(2026, 12, 23, 11, 0, tzinfo=ROME)
    create_appointment(
        db,
        phone="393331110001",
        client_name="Anna Verdi",
        service_id=plantare.id,
        start_at=start,
        now=FROZEN_NOW,
    )
    with pytest.raises(BookingError, match="non è più disponibile"):
        create_appointment(
            db,
            phone="393331110002",
            client_name="Paolo Neri",
            service_id=plantare.id,
            start_at=start,
            now=FROZEN_NOW,
        )


def test_overlapping_different_start_is_rejected(db, plantare, facciale):
    create_appointment(
        db,
        phone="393331110001",
        client_name="Anna Verdi",
        service_id=plantare.id,
        start_at=datetime(2026, 12, 23, 10, 0, tzinfo=ROME),
        now=FROZEN_NOW,
    )
    with pytest.raises(BookingError):
        create_appointment(
            db,
            phone="393331110002",
            client_name="Paolo Neri",
            service_id=facciale.id,
            start_at=datetime(2026, 12, 23, 10, 20, tzinfo=ROME),
            now=FROZEN_NOW,
        )


def test_cancel_frees_the_slot(db, plantare):
    start = datetime(2026, 12, 23, 15, 0, tzinfo=ROME)
    appointment = create_appointment(
        db,
        phone="393331110003",
        client_name="Giulia",
        service_id=plantare.id,
        start_at=start,
        now=FROZEN_NOW,
    )
    cancel_appointment(db, appointment.id, phone="393331110003")
    slots = available_slots(db, plantare, start.date(), now=FROZEN_NOW)
    assert start in slots
    assert list_upcoming_appointments(db, "393331110003", now=FROZEN_NOW) == []


def test_cancel_rejects_other_phone(db, plantare):
    appointment = make_appointment(db, plantare, datetime(2026, 12, 23, 16, 0, tzinfo=ROME), phone="393331110010")
    with pytest.raises(BookingError, match="non appartiene"):
        cancel_appointment(db, appointment.id, phone="393339990000")


def test_reschedule_moves_appointment_and_frees_old_slot(db, plantare):
    old_start = datetime(2026, 12, 23, 9, 0, tzinfo=ROME)
    new_start = datetime(2026, 12, 23, 11, 0, tzinfo=ROME)
    appointment = create_appointment(
        db,
        phone="393331110004",
        client_name="Sara",
        service_id=plantare.id,
        start_at=old_start,
        now=FROZEN_NOW,
    )
    updated = reschedule_appointment(db, appointment.id, new_start, phone="393331110004", now=FROZEN_NOW)
    assert ensure_aware(updated.start_at) == new_start
    slots = available_slots(db, plantare, old_start.date(), now=FROZEN_NOW)
    assert old_start in slots
    assert new_start not in slots


def test_reschedule_onto_busy_slot_fails(db, plantare):
    first = create_appointment(
        db,
        phone="393331110005",
        client_name="Uno",
        service_id=plantare.id,
        start_at=datetime(2026, 12, 23, 9, 0, tzinfo=ROME),
        now=FROZEN_NOW,
    )
    create_appointment(
        db,
        phone="393331110006",
        client_name="Due",
        service_id=plantare.id,
        start_at=datetime(2026, 12, 23, 11, 0, tzinfo=ROME),
        now=FROZEN_NOW,
    )
    with pytest.raises(BookingError, match="non è disponibile"):
        reschedule_appointment(
            db,
            first.id,
            datetime(2026, 12, 23, 11, 0, tzinfo=ROME),
            phone="393331110005",
            now=FROZEN_NOW,
        )
