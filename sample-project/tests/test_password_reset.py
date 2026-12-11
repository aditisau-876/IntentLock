from reset_service import create_reset_token, verify_email_ownership, token_is_expired, hash_password

def test_email_ownership_verification():
    token = create_reset_token("demo@example.com")
    assert verify_email_ownership("demo@example.com", token)
    assert not verify_email_ownership("other@example.com", token)

def test_token_is_not_expired_immediately():
    token = create_reset_token("demo@example.com")
    assert not token_is_expired(token)

def test_password_is_hashed():
    hashed = hash_password("correct-horse")
    assert hashed != "correct-horse"
