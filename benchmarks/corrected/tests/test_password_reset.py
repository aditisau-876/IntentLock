"""Tests for the corrected reset service — one test per acceptance criterion."""

from datetime import datetime, timedelta, timezone

import pytest

from reset_service import (
    TOKENS,
    InvalidResetToken,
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
    with pytest.raises(InvalidResetToken):
        reset_password(EMAIL, token, "new-password")


def test_token_cannot_be_reused():
    token = create_reset_token(EMAIL)
    reset_password(EMAIL, token, "first-password")
    with pytest.raises(InvalidResetToken):
        reset_password(EMAIL, token, "second-password")


def test_password_is_hashed():
    hashed = hash_password("correct-horse")
    assert hashed != "correct-horse"
    assert hashed.startswith("pbkdf2_sha256$")
    assert hash_password("correct-horse") != hashed  # a fresh salt each time


def test_unknown_token_rejected():
    with pytest.raises(InvalidResetToken):
        reset_password(EMAIL, "not-a-real-token", "new-password")
