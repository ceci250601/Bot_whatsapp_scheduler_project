import re


def strip_whatsapp_prefix(raw: str) -> str:
    value = (raw or "").strip()
    if value.lower().startswith("whatsapp:"):
        value = value.split(":", 1)[1].strip()
    return value


def normalize_phone(raw: str) -> str:
    digits = re.sub(r"\D", "", strip_whatsapp_prefix(raw))
    if digits.startswith("00"):
        digits = digits[2:]
    if len(digits) == 10 and digits.startswith("3"):
        digits = "39" + digits
    if not digits:
        raise ValueError("Numero di telefono non valido")
    return digits
