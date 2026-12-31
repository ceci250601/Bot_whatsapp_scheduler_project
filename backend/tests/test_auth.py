from app.models import Appointment, User, UserSession
from app.security import hash_password, hash_session_token


def test_register_trims_names_and_login_returns_session(client):
    client.headers.pop("Authorization", None)
    created = client.post(
        "/api/auth/register",
        json={
            "nome": "  Anna  ",
            "cognome": " Verdi ",
            "email": "Anna@Example.com",
            "password": "password123",
            "phone": "3339876543",
        },
    )
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["nome"] == "Anna"
    assert body["cognome"] == "Verdi"
    assert body["email"] == "anna@example.com"
    assert "password" not in body
    assert "token" not in body

    logged = client.post("/api/auth/login", json={"email": "anna@example.com", "password": "password123"})
    assert logged.status_code == 200, logged.text
    token = logged.json()["token"]
    assert token
    assert "password" not in logged.json()

    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["nome"] == "Anna"
    assert me.json()["cognome"] == "Verdi"


def test_register_rejects_blank_or_short_names(client):
    client.headers.pop("Authorization", None)
    blank = client.post(
        "/api/auth/register",
        json={
            "nome": "   ",
            "cognome": "Rossi",
            "email": "blank@example.com",
            "password": "password123",
            "phone": "3331234567",
        },
    )
    assert blank.status_code == 400
    short = client.post(
        "/api/auth/register",
        json={
            "nome": "A",
            "cognome": "Rossi",
            "email": "short@example.com",
            "password": "password123",
            "phone": "3331234567",
        },
    )
    assert short.status_code == 400


def test_existing_user_without_name_can_login_and_set_profile(client, db):
    client.headers.pop("Authorization", None)
    db.add(
        User(
            nome="",
            cognome="",
            email="vecchio@example.com",
            password_hash=hash_password("password123"),
            phone="3330001112",
        )
    )
    db.commit()

    logged = client.post("/api/auth/login", json={"email": "vecchio@example.com", "password": "password123"})
    assert logged.status_code == 200, logged.text
    assert logged.json()["needs_name"] is True
    token = logged.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    updated = client.patch("/api/auth/me", headers=headers, json={"nome": "Luca", "cognome": "Neri"})
    assert updated.status_code == 200, updated.text
    assert updated.json()["nome"] == "Luca"
    assert updated.json()["needs_name"] is False


def test_logout_revokes_session_and_protected_api(client):
    token = client.headers["Authorization"].split(" ", 1)[1]
    assert client.get("/api/settings").status_code == 200
    logged_out = client.post("/api/auth/logout")
    assert logged_out.status_code == 200
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/settings").status_code == 401
    assert client.get("/api/settings", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_delete_account_requires_password_and_removes_only_that_user(client, db, plantare):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from tests.conftest import make_appointment

    other = client.post(
        "/api/auth/register",
        json={
            "nome": "Sara",
            "cognome": "Blu",
            "email": "sara@example.com",
            "password": "password123",
            "phone": "3334445566",
        },
    )
    assert other.status_code == 200, other.text
    appointment = make_appointment(
        db,
        plantare,
        datetime(2026, 12, 24, 10, 0, tzinfo=ZoneInfo("Europe/Rome")),
    )
    appointment_id = appointment.id

    token = client.headers["Authorization"].split(" ", 1)[1]
    wrong = client.request("DELETE", "/api/auth/me", json={"password": "sbagliata"})
    assert wrong.status_code == 403
    assert wrong.json()["detail"] == "Password non corretta."
    assert client.get("/api/auth/me").status_code == 200

    deleted = client.request("DELETE", "/api/auth/me", json={"password": "password123"})
    assert deleted.status_code == 204
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    assert client.get("/api/settings", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    assert db.query(User).filter(User.email == "studio@example.com").one_or_none() is None
    assert db.query(UserSession).filter(UserSession.token_hash == hash_session_token(token)).one_or_none() is None
    assert db.query(User).filter(User.email == "sara@example.com").one_or_none() is not None
    assert db.query(Appointment).filter(Appointment.id == appointment_id).one_or_none() is not None

    other_login = client.post("/api/auth/login", json={"email": "sara@example.com", "password": "password123"})
    assert other_login.status_code == 200


def test_protected_api_rejects_missing_token(client):
    client.headers.pop("Authorization", None)
    assert client.get("/api/settings").status_code == 401
    assert client.get("/api/appointments").status_code == 401
