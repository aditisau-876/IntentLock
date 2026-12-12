"""Supabase Auth REST adapter. The service-role key is never used for authentication."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import httpx

from ..config import settings
from ..errors import AppError, AuthError, ConflictError


def configured() -> bool:
    return bool(settings.supabase_url and settings.supabase_anon_key)


def _headers(token: str | None = None) -> dict[str, str]:
    if not configured():
        raise AppError("Supabase is not configured. Set SUPABASE_URL and SUPABASE_ANON_KEY.", status_code=503, code="supabase_not_configured")
    headers = {"apikey": settings.supabase_anon_key, "Content-Type": "application/json"}
    headers["Authorization"] = f"Bearer {token or settings.supabase_anon_key}"
    return headers


def _request(method: str, path: str, *, token: str | None = None, json: dict | None = None) -> dict[str, Any]:
    try:
        response = httpx.request(method, f"{settings.supabase_url}/auth/v1{path}", headers=_headers(token), json=json, timeout=15.0)
    except httpx.HTTPError as exc:
        raise AppError("Supabase Auth is temporarily unavailable.", status_code=503, code="supabase_unavailable") from exc
    try:
        data = response.json() if response.content else {}
    except ValueError:
        data = {}
    if response.is_error:
        message = data.get("msg") or data.get("message") or data.get("error_description") or data.get("error") or "Supabase authentication failed."
        code = str(data.get("code") or data.get("error_code") or "").lower()
        if response.status_code in (400, 409) and any(x in (code + message.lower()) for x in ("already", "registered", "exists")):
            raise ConflictError("An account with this email already exists.")
        if response.status_code in (400, 401, 422):
            raise AuthError("Incorrect email or password." if path.startswith("/token") else str(message))
        raise AppError(str(message), status_code=response.status_code, code="supabase_auth_error")
    return data if isinstance(data, dict) else {}


def signup(email: str, password: str, name: str) -> dict[str, Any]:
    data = _request("POST", "/signup", json={"email": email, "password": password, "data": {"name": name}})
    return _normalise(data)


def signin(email: str, password: str) -> dict[str, Any]:
    data = _request("POST", "/token?grant_type=password", json={"email": email, "password": password})
    return _normalise(data)


def refresh(refresh_token: str) -> dict[str, Any]:
    data = _request("POST", "/token?grant_type=refresh_token", json={"refresh_token": refresh_token})
    return _normalise(data)


def get_user(access_token: str) -> dict[str, Any]:
    data = _request("GET", "/user", token=access_token)
    return data.get("user", data)


def signout(access_token: str) -> None:
    _request("POST", "/logout", token=access_token)


def _normalise(data: dict[str, Any]) -> dict[str, Any]:
    user = data.get("user") or data
    expires_at = data.get("expires_at")
    if not expires_at and data.get("expires_in"):
        expires_at = int(datetime.now(timezone.utc).timestamp()) + int(data["expires_in"])
    return {"token": data.get("access_token"), "refresh_token": data.get("refresh_token"), "expires_at": expires_at, "user": user}


def request_password_recovery(email: str, redirect_to: str | None = None) -> None:
    """Ask Supabase to send a password recovery email."""
    payload: dict[str, Any] = {"email": email}
    if redirect_to:
        payload["redirect_to"] = redirect_to
    _request("POST", "/recover", json=payload)


def update_password(access_token: str, password: str) -> dict[str, Any]:
    """Update the authenticated user's password after a valid recovery link."""
    data = _request("PUT", "/user", token=access_token, json={"password": password})
    return data.get("user", data)
