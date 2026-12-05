import secrets
from typing import Any

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

SESSION_COOKIE = "sentinel_session"
CSRF_COOKIE = "sentinel_csrf"
SESSION_MAX_AGE = 8 * 3600  # 8 hours


def sign_session(payload: dict[str, Any], secret: str) -> str:
    """Sign a session payload using itsdangerous."""
    s = URLSafeTimedSerializer(secret, salt="sentinel-session")
    return s.dumps(payload)


def verify_session(token: str, secret: str, max_age: int = SESSION_MAX_AGE) -> dict[str, Any] | None:
    """Verify and decode a signed session token, or return None if invalid/expired."""
    s = URLSafeTimedSerializer(secret, salt="sentinel-session")
    try:
        return s.loads(token, max_age=max_age)
    except (BadSignature, SignatureExpired):
        return None


def new_csrf_token() -> str:
    """Generate a random CSRF token."""
    return secrets.token_urlsafe(24)
