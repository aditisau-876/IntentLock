"""Password-reset service — BENCHMARK B (corrected).

The same feature as benchmark A, with the gaps closed:

1. reset tokens are consumed on first successful use;
2. passwords use PBKDF2-HMAC-SHA256 with a random per-password salt;
3. every invalid token path raises a domain error (``InvalidResetToken``);
4. expiry is checked inside ``reset_password`` as well as by the helper.

Nothing in this file knows it is a benchmark: IntentLock analyses it exactly
like any uploaded repository.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

RESET_TTL_MINUTES = 15
HASH_ITERATIONS = 200_000
TOKENS: dict[str, dict] = {}


class InvalidResetToken(ValueError):
    """Raised when a reset token is unknown, expired or already used."""


def create_reset_token(email: str) -> str:
    """Issue a random, single-use reset token bound to the given email."""
    token = secrets.token_urlsafe(32)
    TOKENS[token] = {
        "email": email,
        "expires": datetime.now(timezone.utc) + timedelta(minutes=RESET_TTL_MINUTES),
        "used": False,
    }
    return token


def verify_email_ownership(email: str, token: str) -> bool:
    """Return True when the token was issued for this email address."""
    record = TOKENS.get(token)
    if record is None:
        return False
    return hmac.compare_digest(record["email"], email)


def token_is_expired(token: str) -> bool:
    """Return True when the token is unknown or past its validity window."""
    record = TOKENS.get(token)
    if record is None:
        return True
    return datetime.now(timezone.utc) > record["expires"]


def hash_password(password: str) -> str:
    """Hash a password with PBKDF2-HMAC-SHA256 and a per-password salt."""
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, HASH_ITERATIONS)
    return f"pbkdf2_sha256${HASH_ITERATIONS}${salt.hex()}${digest.hex()}"


def reset_password(email: str, token: str, new_password: str) -> dict:
    """Reset the password once, then invalidate the token."""
    record = TOKENS.get(token)
    if record is None:
        raise InvalidResetToken("unknown reset token")
    if record["used"]:
        raise InvalidResetToken("reset token has already been used")
    if not hmac.compare_digest(record["email"], email):
        raise InvalidResetToken("email does not match the token owner")
    if datetime.now(timezone.utc) > record["expires"]:
        raise InvalidResetToken("reset token expired")
    # One-time use: consume the token before returning.
    TOKENS.pop(token, None)
    return {"email": email, "password_hash": hash_password(new_password)}
