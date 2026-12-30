import re


def strip_whatsapp_prefix(raw: str) -> str:
    value = (raw or "").strip()
    if value.lower().startswith("whatsapp:"):
        value = value.split(":", 1)[1].strip()
    return value


ITALIAN_MOBILE_ERROR = (
    "Numero di telefono non valido. Inserisci un cellulare italiano, con o senza +39."
)


def normalize_phone(raw: str) -> str:
    digits = re.sub(r"\D", "", strip_whatsapp_prefix(raw))
    if digits.startswith("00"):
        digits = digits[2:]
    if len(digits) == 10 and digits.startswith("3"):
        digits = "39" + digits
    if not digits:
        raise ValueError("Numero di telefono non valido")
    return digits


def is_italian_mobile(digits: str) -> bool:
    return len(digits) == 12 and digits.startswith("393")


def normalize_italian_mobile(raw: str) -> str:
    try:
        digits = normalize_phone(raw)
    except ValueError as exc:
        raise ValueError(ITALIAN_MOBILE_ERROR) from exc
    if not is_italian_mobile(digits):
        raise ValueError(ITALIAN_MOBILE_ERROR)
    return digits
