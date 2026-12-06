import hashlib
import hmac

from app.core.config import get_settings


def secret_digest(value: str) -> bytes:
    secret = get_settings().session_secret.get_secret_value().encode()
    return hmac.new(secret, value.encode(), hashlib.sha256).digest()


def csrf_token_for_session(session_id: str) -> str:
    return secret_digest(f"csrf:{session_id}").hex()
