from datetime import datetime, timedelta

from app.models import WorkingHour
from app.scheduling.slots import available_days, available_slots
from tests.conftest import FROZEN_NOW, ROME, make_appointment


def test_morning_slots_respect_duration_and_closing(db, plantare):
    day = FROZEN_NOW.date()
    slots = available_slots(db, plantare, day, now=FROZEN_NOW)
    assert slots, "Il mercoledì mattina deve avere slot"
    assert slots[0] == datetime(2026, 12, 23, 9, 0, tzinfo=ROME)
    # 50 minuti: l'ultimo slot del mattino deve finire entro le 13:00
    morning = [slot for slot in slots if slot.hour < 13]
    assert morning[-1] == datetime(2026, 12, 23, 12, 10, tzinfo=ROME)
    for slot in morning:
        assert slot + timedelta(minutes=50) <= datetime(2026, 12, 23, 13, 0, tzinfo=ROME)


def test_lunch_break_has_no_slots(db, facciale):
    slots = available_slots(db, facciale, FROZEN_NOW.date(), now=FROZEN_NOW)
    lunch = [slot for slot in slots if datetime(2026, 12, 23, 13, 0, tzinfo=ROME) <= slot < datetime(2026, 12, 23, 14, 30, tzinfo=ROME)]
    assert lunch == []
    afternoon = [slot for slot in slots if slot >= datetime(2026, 12, 23, 14, 30, tzinfo=ROME)]
    assert afternoon[0] == datetime(2026, 12, 23, 14, 30, tzinfo=ROME)


def test_existing_booking_blocks_overlapping_slots(db, plantare):
    start = datetime(2026, 12, 23, 10, 0, tzinfo=ROME)
    make_appointment(db, plantare, start)
    slots = available_slots(db, plantare, FROZEN_NOW.date(), now=FROZEN_NOW)
    blocked = datetime(2026, 12, 23, 10, 0, tzinfo=ROME)
    overlapping = datetime(2026, 12, 23, 9, 20, tzinfo=ROME)  # 9:20-10:10 si sovrappone a 10:00-10:50
    free_after = datetime(2026, 12, 23, 10, 50, tzinfo=ROME)
    assert blocked not in slots
    assert overlapping not in slots
    assert free_after in slots


def test_min_notice_hides_imminent_slots(db, facciale):
    now = datetime(2026, 12, 23, 9, 10, tzinfo=ROME)
    slots = available_slots(db, facciale, now.date(), now=now)
    assert datetime(2026, 12, 23, 9, 10, tzinfo=ROME) not in slots
    assert datetime(2026, 12, 23, 10, 10, tzinfo=ROME) in slots


def test_sunday_closed(db, plantare):
    sunday = datetime(2026, 12, 27, 8, 0, tzinfo=ROME)
    assert available_slots(db, plantare, sunday.date(), now=sunday) == []


def test_available_days_skip_closed_sunday(db, plantare):
    days = available_days(db, plantare, now=FROZEN_NOW)
    assert FROZEN_NOW.date() in days
    assert datetime(2026, 12, 27, tzinfo=ROME).date() not in days


def test_saturday_morning_only(db, plantare):
    saturday = datetime(2026, 12, 26, 8, 0, tzinfo=ROME)
    slots = available_slots(db, plantare, saturday.date(), now=saturday)
    assert slots
    assert all(slot.hour < 13 for slot in slots)


def test_custom_hours_are_used(db, facciale):
    db.query(WorkingHour).delete()
    db.add(WorkingHour(weekday=2, start_time=datetime.strptime("16:00", "%H:%M").time(), end_time=datetime.strptime("18:00", "%H:%M").time()))
    db.commit()
    slots = available_slots(db, facciale, FROZEN_NOW.date(), now=FROZEN_NOW)
    assert slots[0].hour == 16
    assert all(slot.hour >= 16 for slot in slots)
