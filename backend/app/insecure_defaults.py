"""Rileva i valori di sviluppo senza esporre i segreti."""

from app.config import get_settings

INSECURE_DEFAULTS = {
    "PRIVACY_HASH_PEPPER": {
        "cambia-questo-pepper-in-produzione",
        "CHANGE_ME_GENERATE_SECURE_RANDOM_VALUE",
    },
    "META_VERIFY_TOKEN": {
        "riflessologia-verify-token",
        "CHANGE_ME_IN_PRODUCTION",
    },
}


def insecure_default_warnings() -> list[str]:
    settings = get_settings()
    warnings: list[str] = []
    if settings.privacy_hash_pepper in INSECURE_DEFAULTS["PRIVACY_HASH_PEPPER"]:
        warnings.append("PRIVACY_HASH_PEPPER usa ancora il valore di sviluppo")
    if settings.meta_verify_token in INSECURE_DEFAULTS["META_VERIFY_TOKEN"]:
        warnings.append("META_VERIFY_TOKEN usa ancora il valore di sviluppo")
    if "scheduler:scheduler@" in (settings.database_url or ""):
        warnings.append("POSTGRES_PASSWORD usa ancora il valore di sviluppo")
    return warnings


def insecure_defaults_active() -> bool:
    return bool(insecure_default_warnings())
