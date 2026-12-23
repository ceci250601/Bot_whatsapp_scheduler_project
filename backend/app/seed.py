from datetime import time

from sqlalchemy.orm import Session

from app.models import Service, WorkingHour

DEFAULT_SERVICES = [
    {
        "name": "Riflessologia plantare",
        "short_name": "Plantare",
        "duration_minutes": 50,
        "description": "Trattamento completo ai piedi, 50 minuti.",
    },
    {
        "name": "Riflessologia facciale",
        "short_name": "Facciale",
        "duration_minutes": 40,
        "description": "Trattamento viso, 40 minuti.",
    },
    {
        "name": "Prima seduta + consulenza",
        "short_name": "Prima seduta",
        "duration_minutes": 60,
        "description": "Primo incontro con consulenza, 60 minuti.",
    },
]

# weekday: 0 = lunedì
DEFAULT_HOURS = [
    *[(day, time(9, 0), time(13, 0)) for day in range(0, 5)],
    *[(day, time(14, 30), time(19, 0)) for day in range(0, 5)],
    (5, time(9, 0), time(13, 0)),
]


def seed_if_empty(db: Session) -> None:
    if db.query(Service).count() == 0:
        for item in DEFAULT_SERVICES:
            db.add(Service(**item, active=True))
    if db.query(WorkingHour).count() == 0:
        for weekday, start, end in DEFAULT_HOURS:
            db.add(WorkingHour(weekday=weekday, start_time=start, end_time=end))
    db.commit()
