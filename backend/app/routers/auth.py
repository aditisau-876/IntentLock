"""Authentication endpoints backed by Supabase Auth and persistent throttling."""
from __future__ import annotations

import hashlib
import hmac
from datetime import timedelta

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from ..config import settings
from ..db import get_db
from ..deps import get_current_user, require_user, sync_supabase_profile
from ..errors import AppError, AuthError, RateLimitError
from ..models import AuthRateLimit, User, utcnow
from ..schemas import (
    AuthResponse,
    LoginRequest,
    PasswordRecoveryRequest,
    PasswordUpdateRequest,
    RefreshRequest,
    RegisterRequest,
    UserOut,
)
from ..services import supabase_auth

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _client_key(request: Request, namespace: str, identity: str) -> str:
    # Store only an HMAC digest, not raw IP addresses or email addresses. The
    # Supabase server secret is stable across workers and never leaves backend.
    host = request.client.host if request.client else "unknown"
    raw = f"{namespace}:{host}:{identity.strip().lower()}".encode("utf-8")
    secret = settings.supabase_service_role_key or settings.supabase_anon_key or "intentlock-local-throttle-key"
    return hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()


def _rate_row(db: Session, key: str) -> AuthRateLimit | None:
    return db.query(AuthRateLimit).filter(AuthRateLimit.key == key).with_for_update().first()


def _check_limit(db: Session, key: str, *, max_requests: int, window_seconds: int) -> None:
    row = _rate_row(db, key)
    now = utcnow()
    if row and row.blocked_until and row.blocked_until > now:
        retry = max(1, int((row.blocked_until - now).total_seconds()))
        raise RateLimitError(f"Too many attempts. Try again in approximately {retry} seconds.")
    if row and (now - row.window_started_at).total_seconds() >= window_seconds:
        row.failures = 0
        row.window_started_at = now
        row.blocked_until = None
        db.commit()


def _record_failure(db: Session, key: str, *, max_requests: int, window_seconds: int, lockout_seconds: int) -> None:
    now = utcnow()
    row = _rate_row(db, key)
    if row is None:
        row = AuthRateLimit(key=key, failures=0, window_started_at=now)
        db.add(row)
    elif (now - row.window_started_at).total_seconds() >= window_seconds:
        row.failures = 0
        row.window_started_at = now
        row.blocked_until = None
    row.failures += 1
    if row.failures >= max_requests:
        row.blocked_until = now + timedelta(seconds=lockout_seconds)
    # Opportunistic bounded cleanup; only hashed keys are stored.
    db.query(AuthRateLimit).filter(AuthRateLimit.updated_at < now - timedelta(days=2)).delete(synchronize_session=False)
    try:
        db.commit()
    except IntegrityError:
        # Two workers may create the same first-attempt key concurrently.
        # Retry against the row inserted by the winning transaction.
        db.rollback()
        row = _rate_row(db, key)
        if row is None:
            raise
        if (now - row.window_started_at).total_seconds() >= window_seconds:
            row.failures = 0
            row.window_started_at = now
            row.blocked_until = None
        row.failures += 1
        if row.failures >= max_requests:
            row.blocked_until = now + timedelta(seconds=lockout_seconds)
        db.commit()


def _clear_failures(db: Session, key: str) -> None:
    db.query(AuthRateLimit).filter(AuthRateLimit.key == key).delete(synchronize_session=False)
    db.commit()


def _ensure_enabled() -> None:
    if not settings.auth_enabled:
        raise AppError("Authentication is disabled in this deployment.", status_code=400, code="auth_disabled")
    if not supabase_auth.configured():
        raise AppError("Supabase Auth is not configured. Set SUPABASE_URL and SUPABASE_ANON_KEY.", status_code=503, code="supabase_not_configured")


def _auth_response(data: dict, db: Session) -> AuthResponse:
    auth_user = data.get("user") or {}
    user = sync_supabase_profile(db, auth_user)
    expiry = data.get("expires_at")
    from datetime import datetime, timezone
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
    key = _client_key(request, "login", payload.email)
    _check_limit(db, key, max_requests=settings.auth_login_max_failures,
                 window_seconds=settings.auth_login_window_seconds)
    try:
        data = supabase_auth.signin(payload.email, payload.password)
    except AuthError:
        _record_failure(db, key, max_requests=settings.auth_login_max_failures,
                        window_seconds=settings.auth_login_window_seconds,
                        lockout_seconds=settings.auth_login_lockout_seconds)
        raise
    _clear_failures(db, key)
    return _auth_response(data, db)


@router.post("/password/recover", status_code=status.HTTP_202_ACCEPTED)
def recover_password(payload: PasswordRecoveryRequest, request: Request, db: Session = Depends(get_db)) -> dict:
    """Send a recovery email without disclosing whether an account exists."""
    _ensure_enabled()
    key = _client_key(request, "recovery", payload.email)
    _check_limit(db, key, max_requests=settings.auth_recovery_max_requests,
                 window_seconds=settings.auth_recovery_window_seconds)
    try:
        supabase_auth.request_password_recovery(payload.email)
    except AuthError:
        # Keep the public response indistinguishable for unknown accounts.
        pass
    except AppError as exc:
        # Supabase may return a rate-limit error; do not leak account existence.
        if exc.status_code not in (400, 404):
            raise
    _record_failure(db, key, max_requests=settings.auth_recovery_max_requests,
                    window_seconds=settings.auth_recovery_window_seconds,
                    lockout_seconds=settings.auth_recovery_window_seconds)
    return {"message": "If an account exists for that email, a password reset link has been sent."}


@router.post("/password/update")
def update_password(payload: PasswordUpdateRequest, request: Request,
                    user: User | None = Depends(require_user)) -> dict:
    _ensure_enabled()
    token = (request.headers.get("authorization") or "") if request else ""
    token = token[7:].strip() if token.lower().startswith("bearer ") else ""
    if not token:
        raise AuthError("Open the password recovery link before choosing a new password.")
    supabase_auth.update_password(token, payload.password)
    return {"message": "Your password has been updated. You can now sign in with your new password."}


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
            raise AuthError("Sign in to continue.")
        raise AppError("Authentication is disabled; this workspace is shared.", status_code=404, code="auth_disabled")
    return UserOut.model_validate(user)


@router.get("/session")
def session_info(user: User | None = Depends(get_current_user)) -> dict:
    return {"auth_enabled": settings.auth_enabled, "provider": "supabase" if settings.auth_enabled else "disabled",
            "authenticated": user is not None, "user": UserOut.model_validate(user).model_dump() if user else None}
