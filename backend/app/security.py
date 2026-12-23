import base64
import hashlib
import hmac


def verify_meta_signature(app_secret: str, raw_body: bytes, header_value: str | None) -> bool:
    """Verifica X-Hub-Signature-256 (HMAC-SHA256 del body con l'App Secret)."""
    if not app_secret:
        return True
    if not header_value or not header_value.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    received = header_value.split("=", 1)[1].strip()
    return hmac.compare_digest(expected, received)


def verify_twilio_signature(
    auth_token: str,
    url: str,
    params: dict[str, str],
    header_value: str | None,
) -> bool:
    """Verifica X-Twilio-Signature (HMAC-SHA1 di URL + parametri POST ordinati)."""
    if not auth_token:
        return True
    if not header_value:
        return False
    payload = url + "".join(f"{key}{params[key]}" for key in sorted(params))
    digest = hmac.new(auth_token.encode("utf-8"), payload.encode("utf-8"), hashlib.sha1).digest()
    expected = base64.b64encode(digest).decode("ascii")
    return hmac.compare_digest(expected, header_value.strip())
