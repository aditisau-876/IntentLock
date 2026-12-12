"""Authentication endpoints backed by Supabase Auth (no local password storage)."""
from __future__ import annotations

import time
from collections import defaultdict
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..deps import get_current_user, require_user, sync_supabase_profile
from ..errors import AppError, RateLimitError
from ..models import User
from ..schemas import AuthResponse, LoginRequest, RefreshRequest, RegisterRequest, UserOut
from ..services import supabase_auth

router = APIRouter(prefix="/api/auth", tags=["auth"])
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


def _ensure_enabled() -> None:
    if not settings.auth_enabled:
        raise AppError("Authentication is disabled in this deployment.", status_code=400, code="auth_disabled")
    if not supabase_auth.configured():
        raise AppError("Supabase Auth is not configured. Set SUPABASE_URL and SUPABASE_ANON_KEY.", status_code=503, code="supabase_not_configured")


def _auth_response(data: dict, db: Session) -> AuthResponse:
    auth_user = data.get("user") or {}
    user = sync_supabase_profile(db, auth_user)
    expiry = data.get("expires_at")
    expires_at = datetime.fromtimestamp(int(expiry), tz=timezone.utc).replace(tzinfo=None) if expiry else None
    return AuthResponse(token=data.get("token"), refresh_token=data.get("refresh_token"),
                        expires_at=expires_at, email_confirmation_required=not bool(data.get("token")),
                        user=UserOut.model_validate(user))


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, db: Session = Depends(get_db)) -> AuthResponse:
    _ensure_enabled()
    data = supabase_auth.signup(payload.email, payload.password, payload.name or payload.email.split("@")[0])
    return _auth_response(data, db)


@router.post("/login", response_model=AuthResponse)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)) -> AuthResponse:
    _ensure_enabled()
    key = _client_key(request, payload.email)
    _check_throttle(key)
    try:
        data = supabase_auth.signin(payload.email, payload.password)
    except AppError:
        _failures[key].append(time.time())
        raise
    _failures.pop(key, None)
    return _auth_response(data, db)


@router.post("/refresh", response_model=AuthResponse)
def refresh_session(payload: RefreshRequest, db: Session = Depends(get_db)) -> AuthResponse:
    _ensure_enabled()
    data = supabase_auth.refresh(payload.refresh_token)
    return _auth_response(data, db)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request) -> Response:
    header = request.headers.get("authorization") or ""
    if header.lower().startswith("bearer "):
        token = header[7:].strip()
        if token and supabase_auth.configured():
            supabase_auth.signout(token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=UserOut)
def me(user: User | None = Depends(get_current_user)) -> UserOut:
    if user is None:
        if settings.auth_enabled:
            from ..errors import AuthError
            raise AuthError("Sign in to continue.")
        raise AppError("Authentication is disabled; this workspace is shared.", status_code=404, code="auth_disabled")
    return UserOut.model_validate(user)


@router.get("/session")
def session_info(user: User | None = Depends(get_current_user)) -> dict:
    return {"auth_enabled": settings.auth_enabled, "provider": "supabase" if settings.auth_enabled else "disabled",
            "authenticated": user is not None, "user": UserOut.model_validate(user).model_dump() if user else None}
