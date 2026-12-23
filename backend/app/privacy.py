"""Privacy-first helpers: HMAC phone hashes, display codes, in-memory PII."""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
from dataclasses import dataclass, field

from app.config import get_settings
from app.phones import normalize_phone

logger = logging.getLogger(__name__)

# PII vive solo in memoria per la durata del processo, mai su PostgreSQL.
_SESSION_PII: dict[str, "SessionPII"] = {}


@dataclass
class SessionPII:
    phone: str = ""
    client_name: str = ""
    profile_name: str = ""
    extras: dict[str, str] = field(default_factory=dict)


def privacy_enabled() -> bool:
    return bool(get_settings().privacy_minimal_db)


def looks_like_hash(value: str) -> bool:
    raw = (value or "").strip().lower()
    return len(raw) == 64 and all(char in "0123456789abcdef" for char in raw)


def hash_phone(phone: str) -> str:
    if looks_like_hash(phone):
        return phone.strip().lower()
    settings = get_settings()
    pepper = (settings.privacy_hash_pepper or "").encode("utf-8")
    if not pepper:
        raise RuntimeError("PRIVACY_HASH_PEPPER è obbligatorio quando PRIVACY_MINIMAL_DB=true")
    normalized = normalize_phone(phone)
    return hmac.new(pepper, normalized.encode("utf-8"), hashlib.sha256).hexdigest()


def display_code_for_hash(phone_hash: str) -> str:
    return f"Cliente #{phone_hash[:4].upper()}"


def storage_key(phone: str) -> str:
    """Chiave persistita: hash in privacy mode, altrimenti il numero normalizzato."""
    if looks_like_hash(phone):
        return phone.strip().lower()
    normalized = normalize_phone(phone)
    if privacy_enabled():
        return hash_phone(normalized)
    return normalized


def remember_session(
    phone: str,
    *,
    client_name: str | None = None,
    profile_name: str | None = None,
) -> str:
    key = storage_key(phone)
    current = _SESSION_PII.get(key) or SessionPII()
    if not looks_like_hash(phone):
        current.phone = normalize_phone(phone)
    if client_name:
        current.client_name = client_name.strip()
    if profile_name:
        current.profile_name = profile_name.strip()
    _SESSION_PII[key] = current
    return key


def session_for(key: str) -> SessionPII:
    return _SESSION_PII.get(key) or SessionPII()


def clear_sessions() -> None:
    _SESSION_PII.clear()


def public_client_name(real_name: str, phone_hash: str) -> str:
    if privacy_enabled():
        return display_code_for_hash(phone_hash)
    return real_name


_URL_RE = re.compile(r"https?://[^\s]+")
_PHONE_RE = re.compile(r"\+?\d[\d\s().-]{7,}\d")


def redact_text(text: str, *secrets: str) -> str:
    redacted = text or ""
    urls: list[str] = []

    def _stash(match: re.Match[str]) -> str:
        urls.append(match.group(0))
        return f"\x00URL{len(urls) - 1}\x00"

    redacted = _URL_RE.sub(_stash, redacted)
    for secret in secrets:
        value = (secret or "").strip()
        if len(value) >= 2:
            redacted = redacted.replace(value, "[dato riservato]")
    redacted = _PHONE_RE.sub("[numero]", redacted)
    for index, url in enumerate(urls):
        redacted = redacted.replace(f"\x00URL{index}\x00", url)
    return redacted


def safe_log(message: str, *args: object) -> None:
    if privacy_enabled():
        logger.info(message, *args)
        return
    logger.info(message, *args)
