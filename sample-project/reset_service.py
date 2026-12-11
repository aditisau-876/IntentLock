from datetime import datetime, timedelta, timezone
import hashlib
import secrets

TOKENS = {}

def create_reset_token(email: str) -> str:
    token = secrets.token_urlsafe(24)
    TOKENS[token] = {"email": email, "expires": datetime.now(timezone.utc) + timedelta(minutes=15)}
    return token

def verify_email_ownership(email: str, token: str) -> bool:
    record = TOKENS.get(token)
    return bool(record and record["email"] == email)

def token_is_expired(token: str) -> bool:
    record = TOKENS.get(token)
    return not record or datetime.now(timezone.utc) > record["expires"]

def hash_password(password: str) -> str:
    # Demo only: production should use Argon2id or bcrypt with proper parameters.
    return hashlib.sha256(password.encode()).hexdigest()

def reset_password(email: str, token: str, new_password: str):
    if not verify_email_ownership(email, token):
        raise ValueError("Email verification failed")
    if token_is_expired(token):
        raise ValueError("Token expired")
    # INTENTIONAL DEMO GAP: token is not invalidated after successful use.
    return {"email": email, "password_hash": hash_password(new_password)}
