"""Tests for the intentionally incomplete reset service.

Five tests pass. ``test_invalid_token_rejected`` fails on purpose: the service
raises ``KeyError`` for an unknown token instead of a domain error, which is
exactly the kind of gap an AI coding agent tends to leave behind.
"""

from datetime import datetime, timedelta, timezone

import pytest

from reset_service import (
    TOKENS,
    create_reset_token,
    hash_password,
    reset_password,
    token_is_expired,
    verify_email_ownership,
)

EMAIL = "demo@example.com"


def test_reset_token_is_generated():
    token = create_reset_token(EMAIL)
    assert isinstance(token, str)
    assert len(token) >= 20
    assert TOKENS[token]["email"] == EMAIL


def test_email_ownership_verification():
    token = create_reset_token(EMAIL)
    assert verify_email_ownership(EMAIL, token) is True
    assert verify_email_ownership("attacker@example.com", token) is False


def test_expired_token_rejected():
    token = create_reset_token(EMAIL)
    TOKENS[token]["expires"] = datetime.now(timezone.utc) - timedelta(minutes=1)
    assert token_is_expired(token) is True
    with pytest.raises(ValueError):
        reset_password(EMAIL, token, "new-password")


def test_password_is_hashed():
    hashed = hash_password("correct-horse")
    assert hashed != "correct-horse"


def test_invalid_token_rejected():
    # Fails in this repository: reset_password raises KeyError, not ValueError.
    with pytest.raises(ValueError):
        reset_password(EMAIL, "not-a-real-token", "new-password")
