"""Password-reset service — BENCHMARK A (intentionally incomplete).

This module is a realistic but deliberately flawed implementation of a password
reset flow. The gaps are marked with ``BENCHMARK GAP`` and are what IntentLock
is expected to detect:

1. reset tokens are never invalidated, so they can be reused;
2. passwords are hashed with a bare SHA-256 digest instead of a
   password-hashing algorithm with a per-password salt;
3. an unknown token raises ``KeyError`` instead of a clear domain error.

Token expiry and email-ownership verification *are* implemented, which is what
makes this a useful benchmark: the analyser must not report everything as
missing, and it must not report everything as satisfied either.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

RESET_TTL_MINUTES = 15
TOKENS: dict[str, dict] = {}


def create_reset_token(email: str) -> str:
    """Issue a random reset token bound to the given email address."""
    token = secrets.token_urlsafe(32)
    TOKENS[token] = {
        "email": email,
        "expires": datetime.now(timezone.utc) + timedelta(minutes=RESET_TTL_MINUTES),
    }
    return token


def verify_email_ownership(email: str, token: str) -> bool:
    """Return True when the token was issued for this email address."""
    record = TOKENS.get(token)
    if record is None:
        return False
    return record["email"] == email


def token_is_expired(token: str) -> bool:
    """Return True when the token is unknown or past its validity window."""
    record = TOKENS.get(token)
    if record is None:
        return True
    return datetime.now(timezone.utc) > record["expires"]


def hash_password(password: str) -> str:
    # BENCHMARK GAP: a bare SHA-256 digest is fast and unsalted, so it is not a
    # password-hashing algorithm.
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def reset_password(email: str, token: str, new_password: str) -> dict:
    """Reset the password for ``email`` when the token is valid."""
    # BENCHMARK GAP: an unknown token raises KeyError instead of a clear error.
    record = TOKENS[token]
    if record["email"] != email:
        raise ValueError("email does not match the token owner")
    if token_is_expired(token):
        raise ValueError("reset token expired")
    # BENCHMARK GAP: the token is never invalidated, so it can be replayed.
    return {"email": email, "password_hash": hash_password(new_password)}
