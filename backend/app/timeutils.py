from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.config import get_settings

WEEKDAYS_IT = ["lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"]
WEEKDAYS_SHORT_IT = ["lun", "mar", "mer", "gio", "ven", "sab", "dom"]
MONTHS_IT = [
    "gennaio",
    "febbraio",
    "marzo",
    "aprile",
    "maggio",
    "giugno",
    "luglio",
    "agosto",
    "settembre",
    "ottobre",
    "novembre",
    "dicembre",
]


def tz() -> ZoneInfo:
    return ZoneInfo(get_settings().timezone)


def now_local() -> datetime:
    return datetime.now(tz())


def ensure_aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        # SQLite può restituire valori naive: in persistenza usiamo UTC.
        value = value.replace(tzinfo=ZoneInfo("UTC"))
    return value.astimezone(tz())


def combine_local(day: date, clock: time) -> datetime:
    return datetime.combine(day, clock, tzinfo=tz())


def format_day(day: date) -> str:
    return f"{WEEKDAYS_IT[day.weekday()]} {day.day} {MONTHS_IT[day.month - 1]}"


def format_day_short(day: date) -> str:
    label = f"{WEEKDAYS_SHORT_IT[day.weekday()]} {day.day} {MONTHS_IT[day.month - 1][:3]}"
    return label[:24]


def format_time(value: datetime | time) -> str:
    if isinstance(value, datetime):
        value = ensure_aware(value).timetz().replace(tzinfo=None)
    return value.strftime("%H:%M")


def format_datetime(value: datetime) -> str:
    local = ensure_aware(value)
    return f"{format_day(local.date())} alle {format_time(local)}"


def add_minutes(value: datetime, minutes: int) -> datetime:
    return value + timedelta(minutes=minutes)
