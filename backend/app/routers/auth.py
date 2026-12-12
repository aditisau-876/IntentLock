"""Authentication endpoints with PBKDF2 password hashing and opaque sessions."""

from __future__ import annotations

import time
from collections import defaultdict
from datetime import timedelta

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..deps import get_current_user, require_user
from ..errors import AppError, AuthError, ConflictError, RateLimitError
from ..models import User, UserSession, utcnow
from ..schemas import AuthResponse, LoginRequest, RegisterRequest, UserOut
from ..security.passwords import hash_password, hash_token, new_session_token

router = APIRouter(prefix="/api/auth", tags=["auth"])

# Per-process brute-force protection. A multi-worker deployment should move this
# to Redis, which is documented in ARCHITECTURE.md.
_WINDOW_SECONDS = 300
_MAX_FAILURES = 10
_failures: dict[str, list[float]] = defaultdict(list)


def _client_key(request: Request, email: str) -> str:
    host = request.client.host if request.client else "unknown"
    return f"{host}:{email}"


def _check_throttle(key: str) -> None:
    now = time.time()
    attempts = [stamp for stamp in _failures.get(key, []) if now - stamp < _WINDOW_SECONDS]
    _failures[key] = attempts
    if len(attempts) >= _MAX_FAILURES:
        raise RateLimitError("Too many failed sign-in attempts. Try again in a few minutes.")


def _record_failure(key: str) -> None:
    _failures[key].append(time.time())


def _issue_session(db: Session, user: User) -> AuthResponse:
    raw, hashed = new_session_token()
    expires_at = utcnow() + timedelta(hours=settings.session_ttl_hours)
    db.add(UserSession(user_id=user.id, token_hash=hashed, expires_at=expires_at))
    db.commit()
    return AuthResponse(
        token=raw,
        expires_at=expires_at,
        user=UserOut.model_validate(user),
    )


def _ensure_enabled() -> None:
    if not settings.auth_enabled:
        raise AppError(
            "Authentication is disabled in this deployment (AUTH_ENABLED=false).",
            status_code=400,
            code="auth_disabled",
        )


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, db: Session = Depends(get_db)) -> AuthResponse:
    _ensure_enabled()
    existing = db.query(User).filter(User.email == payload.email).first()
    if existing:
        raise ConflictError("An account with this email already exists.")
    user = User(
        email=payload.email,
        name=payload.name or payload.email.split("@")[0],
        password_hash=hash_password(payload.password),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return _issue_session(db, user)


@router.post("/login", response_model=AuthResponse)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)) -> AuthResponse:
    _ensure_enabled()
    key = _client_key(request, payload.email)
    _check_throttle(key)
    user = db.query(User).filter(User.email == payload.email).first()
    from ..security.passwords import verify_password

    if not user or not verify_password(payload.password, user.password_hash):
        _record_failure(key)
        raise AuthError("Incorrect email or password.")
    _failures.pop(key, None)
    return _issue_session(db, user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request, db: Session = Depends(get_db)) -> Response:
    header = request.headers.get("authorization") or ""
    if header.lower().startswith("bearer "):
        token = header[7:].strip()
        session = (
            db.query(UserSession).filter(UserSession.token_hash == hash_token(token)).first()
        )
        if session:
            db.delete(session)
            db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=UserOut)
def me(user: User | None = Depends(get_current_user)) -> UserOut:
    if user is None:
        if settings.auth_enabled:
            raise AuthError("Sign in to continue.")
        raise AppError(
            "Authentication is disabled; every project in this workspace is shared.",
            status_code=404,
            code="auth_disabled",
        )
    return UserOut.model_validate(user)


@router.get("/session")
def session_info(user: User | None = Depends(get_current_user)) -> dict:
    return {
        "auth_enabled": settings.auth_enabled,
        "authenticated": user is not None,
        "user": UserOut.model_validate(user).model_dump() if user else None,
    }
