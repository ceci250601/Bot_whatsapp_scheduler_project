"""Endpoint autenticazione: registrazione, login, profilo e logout."""

import secrets

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User, UserSession
from app.security import hash_password, hash_session_token, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])

NAME_MAX = 80
PASSWORD_MIN = 8
PASSWORD_MAX = 72


class RegisterRequest(BaseModel):
    nome: str
    cognome: str
    email: str
    password: str
    phone: str
    is_meta_number: bool = False


class LoginRequest(BaseModel):
    email: str
    password: str


class ProfileUpdate(BaseModel):
    nome: str
    cognome: str


class DeleteAccountRequest(BaseModel):
    password: str


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str
    confirm_password: str


def clean_name(value: str, label: str) -> str:
    cleaned = " ".join((value or "").split())
    if len(cleaned) < 2 or len(cleaned) > NAME_MAX:
        raise HTTPException(status_code=400, detail=f"Inserisci un {label} valido, da 2 a {NAME_MAX} caratteri.")
    return cleaned


def clean_email(value: str) -> str:
    cleaned = (value or "").strip().lower()
    if "@" not in cleaned or "." not in cleaned.split("@")[-1] or len(cleaned) > 255:
        raise HTTPException(status_code=400, detail="Inserisci un'email valida.")
    return cleaned


def clean_password(value: str) -> str:
    if not isinstance(value, str) or len(value) < PASSWORD_MIN or len(value.encode("utf-8")) > PASSWORD_MAX:
        raise HTTPException(
            status_code=400,
            detail=f"La password deve avere almeno {PASSWORD_MIN} caratteri.",
        )
    return value


def public_user(user: User) -> dict:
    return {
        "id": user.id,
        "nome": " ".join((user.nome or "").split()),
        "cognome": " ".join((user.cognome or "").split()),
        "email": user.email,
        "phone": user.phone,
        "first_login": user.first_login,
        "is_meta_number": user.is_meta_number,
        "needs_name": not (user.nome or "").strip() or not (user.cognome or "").strip(),
    }


def _bearer_token(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Accesso richiesto.")
    token = authorization.split(" ", 1)[1].strip()
    if not token:
        raise HTTPException(status_code=401, detail="Accesso richiesto.")
    return token


def get_current_user(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> User:
    token = _bearer_token(authorization)
    session = db.query(UserSession).filter(UserSession.token_hash == hash_session_token(token)).one_or_none()
    if session is None:
        raise HTTPException(status_code=401, detail="Sessione scaduta. Accedi di nuovo.")
    user = db.query(User).filter(User.id == session.user_id).one_or_none()
    if user is None:
        raise HTTPException(status_code=401, detail="Sessione scaduta. Accedi di nuovo.")
    return user


def _issue_session(db: Session, user: User) -> str:
    token = secrets.token_urlsafe(32)
    db.add(UserSession(user_id=user.id, token_hash=hash_session_token(token)))
    db.commit()
    return token


@router.post("/register")
def register(data: RegisterRequest, db: Session = Depends(get_db)):
    nome = clean_name(data.nome, "nome")
    cognome = clean_name(data.cognome, "cognome")
    email = clean_email(data.email)
    password = clean_password(data.password)
    phone = " ".join((data.phone or "").split())
    if len(phone) < 6 or len(phone) > 80:
        raise HTTPException(status_code=400, detail="Inserisci un numero di telefono valido.")

    existing = db.query(User).filter(User.email == email).first()
    if existing:
        raise HTTPException(status_code=400, detail="Email già registrata")

    user = User(
        nome=nome,
        cognome=cognome,
        email=email,
        password_hash=hash_password(password),
        phone=phone,
        first_login=True,
        is_meta_number=data.is_meta_number,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return public_user(user)


@router.post("/login")
def login(data: LoginRequest, db: Session = Depends(get_db)):
    email = (data.email or "").strip().lower()
    user = db.query(User).filter(User.email == email).first()
    if not user or not verify_password(data.password or "", user.password_hash):
        raise HTTPException(status_code=401, detail="Credenziali non valide")
    token = _issue_session(db, user)
    payload = public_user(user)
    payload["token"] = token
    return payload


@router.get("/me")
def read_me(user: User = Depends(get_current_user)):
    return public_user(user)


@router.patch("/me")
def update_me(data: ProfileUpdate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    user.nome = clean_name(data.nome, "nome")
    user.cognome = clean_name(data.cognome, "cognome")
    db.add(user)
    db.commit()
    db.refresh(user)
    return public_user(user)


@router.delete("/me", status_code=204)
def delete_me(
    data: DeleteAccountRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_password(data.password or "", user.password_hash):
        raise HTTPException(status_code=403, detail="Password non corretta.")
    db.query(UserSession).filter(UserSession.user_id == user.id).delete(synchronize_session=False)
    db.delete(user)
    db.commit()
    return Response(status_code=204)


@router.post("/change-password")
def change_password(
    data: ChangePasswordRequest,
    authorization: str | None = Header(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_password(data.current_password or "", user.password_hash):
        raise HTTPException(status_code=403, detail="Password attuale non corretta.")
    if data.new_password != data.confirm_password:
        raise HTTPException(status_code=400, detail="Le nuove password non coincidono.")
    new_password = clean_password(data.new_password)
    if data.current_password == new_password:
        raise HTTPException(status_code=400, detail="La nuova password deve essere diversa da quella attuale.")
    user.password_hash = hash_password(new_password)
    # Revoca tutte le altre sessioni, lascia quella corrente attiva
    current_token = _bearer_token(authorization)
    db.query(UserSession).filter(
        UserSession.user_id == user.id,
        UserSession.token_hash != hash_session_token(current_token),
    ).delete(synchronize_session=False)
    db.add(user)
    db.commit()
    return {"ok": True}


@router.post("/logout")
def logout(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
):
    token = _bearer_token(authorization)
    session = db.query(UserSession).filter(UserSession.token_hash == hash_session_token(token)).one_or_none()
    if session is not None:
        db.delete(session)
        db.commit()
    return {"ok": True}


@router.post("/first-login-done")
def first_login_done(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    user.first_login = False
    db.add(user)
    db.commit()
    return {"first_login": False}
