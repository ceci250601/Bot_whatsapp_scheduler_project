from datetime import datetime, timedelta

from app.models import Appointment, Service
from tests.conftest import ROME, make_appointment


def test_appointments_month_and_range_filters(client, db, plantare, facciale):
    make_appointment(db, plantare, datetime(2026, 12, 3, 10, 0, tzinfo=ROME), phone="393331110001")
    make_appointment(db, facciale, datetime(2026, 12, 24, 11, 0, tzinfo=ROME), phone="393332220002")
    make_appointment(db, plantare, datetime(2027, 1, 5, 9, 30, tzinfo=ROME), phone="393333330003")

    december = client.get("/api/appointments", params={"month": "2026-12", "status": "confirmed"})
    assert december.status_code == 200
    december_rows = december.json()
    assert len(december_rows) == 2
    assert {row["start_at"][:10] for row in december_rows} == {"2026-12-03", "2026-12-24"}

    ranged = client.get(
        "/api/appointments",
        params={"from_day": "2026-12-20", "to_day": "2026-12-31", "status": "confirmed"},
    )
    assert ranged.status_code == 200
    assert len(ranged.json()) == 1
    assert ranged.json()[0]["service_name"] == facciale.name

    day = client.get("/api/appointments", params={"day": "2026-12-03"})
    assert len(day.json()) == 1

    invalid = client.get("/api/appointments", params={"month": "2026-13"})
    assert invalid.status_code == 400
    assert "AAAA-MM" in invalid.json()["detail"]


def test_agenda_month_snapshot(client, db, plantare):
    make_appointment(db, plantare, datetime(2026, 12, 10, 15, 0, tzinfo=ROME))
    make_appointment(db, plantare, datetime(2026, 11, 28, 10, 0, tzinfo=ROME), phone="393339990000")

    monthly = client.get("/api/agenda", params={"month": "2026-12"})
    assert monthly.status_code == 200
    payload = monthly.json()
    assert payload["month"] == "2026-12"
    assert payload["from_day"] == "2026-12-01"
    assert payload["to_day"] == "2026-12-31"
    assert len(payload["appointments"]) == 1
    assert payload["appointments"][0]["service_name"] == plantare.name

    daily = client.get("/api/agenda", params={"day": "2026-12-10"})
    assert daily.status_code == 200
    assert daily.json()["day"] == "2026-12-10"
    assert len(daily.json()["appointments"]) == 1


def test_delete_service_without_appointments(client):
    created = client.post(
        "/api/services",
        json={
            "name": "Servizio temporaneo",
            "short_name": "Temp",
            "duration_minutes": 25,
            "description": "",
            "active": True,
        },
    ).json()
    deleted = client.delete(f"/api/services/{created['id']}")
    assert deleted.status_code == 204
    ids = [item["id"] for item in client.get("/api/services").json()]
    assert created["id"] not in ids
    missing = client.patch(
        f"/api/services/{created['id']}",
        json={
            "name": "Servizio temporaneo",
            "short_name": "Temp",
            "duration_minutes": 25,
            "description": "",
            "active": True,
        },
    )
    assert missing.status_code == 404
    again = client.delete(f"/api/services/{created['id']}")
    assert again.status_code == 404


def test_delete_service_blocked_by_future_confirmed_appointment(client, db, plantare):
    future = datetime.now(ROME) + timedelta(days=10)
    make_appointment(db, plantare, future.replace(hour=10, minute=0, second=0, microsecond=0))
    response = client.delete(f"/api/services/{plantare.id}")
    assert response.status_code == 409
    assert "appuntamenti confermati futuri" in response.json()["detail"]
    assert db.get(Service, plantare.id) is not None


def test_delete_service_after_cancelling_future_appointment(client, db, plantare):
    future = datetime.now(ROME) + timedelta(days=11)
    appointment = make_appointment(db, plantare, future.replace(hour=10, minute=0, second=0, microsecond=0))
    cancelled = client.post(f"/api/appointments/{appointment.id}/cancel")
    assert cancelled.status_code == 200

    deleted = client.delete(f"/api/services/{plantare.id}")
    assert deleted.status_code == 204
    assert db.get(Service, plantare.id) is None

    db.expire_all()
    stored = db.get(Appointment, appointment.id)
    assert stored is not None
    assert stored.service_id is None
    assert stored.service_name == "Riflessologia plantare"

    listed = client.get("/api/appointments", params={"status": "cancelled"})
    assert listed.status_code == 200
    row = next(item for item in listed.json() if item["id"] == appointment.id)
    assert row["service_name"] == "Riflessologia plantare"
    assert row["service_id"] is None


def test_delete_service_with_only_past_appointments(client, db, facciale):
    past = datetime(2020, 5, 12, 10, 0, tzinfo=ROME)
    appointment = make_appointment(db, facciale, past)
    deleted = client.delete(f"/api/services/{facciale.id}")
    assert deleted.status_code == 204
    assert db.get(Service, facciale.id) is None

    listed = client.get("/api/appointments", params={"day": "2020-05-12"})
    assert listed.status_code == 200
    assert listed.json()[0]["id"] == appointment.id
    assert listed.json()[0]["service_name"] == "Riflessologia facciale"
