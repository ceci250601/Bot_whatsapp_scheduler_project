'''Endpoint autenticazione: registrazione e login.'''
import os
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from pydantic import BaseModel

from app.database import SessionLocal
from app.models import User
from app.security import hash_password, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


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


@router.post("/register")
def register(data: RegisterRequest, db: Session = Depends(get_db)):
    existing = db.query(User).filter(User.email == data.email).first()
    if existing:
        raise HTTPException(status_code=400, detail="Email già registrata")

    if data.is_meta_number:
        os.environ["META_PHONE_NUMBER_ID"] = data.phone

    user = User(
        nome=data.nome,
        cognome=data.cognome,
        email=data.email,
        password_hash=hash_password(data.password),
        phone=data.phone,
        first_login=True,
        is_meta_number=data.is_meta_number,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    return {
        "id": user.id,
        "nome": user.nome,
        "cognome": user.cognome,
        "email": user.email,
        "phone": user.phone,
        "first_login": user.first_login,
        "is_meta_number": user.is_meta_number,
    }


@router.post("/login")
def login(data: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == data.email).first()
    if not user or not verify_password(data.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Credenziali non valide")

    return {
        "id": user.id,
        "nome": user.nome,
        "cognome": user.cognome,
        "email": user.email,
        "phone": user.phone,
        "first_login": user.first_login,
        "is_meta_number": user.is_meta_number,
    }


@router.post("/first-login-done/{user_id}")
def first_login_done(user_id: int, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Utente non trovato")
    user.first_login = False
    db.commit()
    return {"first_login": False}
