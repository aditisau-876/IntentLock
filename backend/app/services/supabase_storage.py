"""Private Supabase Storage adapter for repository ZIP archives."""
from __future__ import annotations

from urllib.parse import quote
import httpx

from ..config import settings
from ..errors import AppError


def enabled() -> bool:
    return bool(settings.supabase_url and settings.supabase_service_role_key and settings.supabase_storage_bucket)


def _url(path: str) -> str:
    bucket = quote(settings.supabase_storage_bucket, safe="")
    object_path = quote(path, safe="/")
    return f"{settings.supabase_url}/storage/v1/object/{bucket}/{object_path}"


def _headers(content_type: str = "application/zip") -> dict[str, str]:
    if not enabled():
        raise AppError("Supabase Storage is not configured. Set SUPABASE_SERVICE_ROLE_KEY.", status_code=503, code="storage_not_configured")
    return {"apikey": settings.supabase_service_role_key,
            "Authorization": f"Bearer {settings.supabase_service_role_key}",
            "Content-Type": content_type, "x-upsert": "true"}


def upload_archive(path: str, content: bytes) -> None:
    try:
        response = httpx.put(_url(path), headers=_headers(), content=content, timeout=60.0)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise AppError("Could not persist the repository archive to Supabase Storage.", status_code=502, code="storage_upload_failed") from exc


def download_archive(path: str) -> bytes:
    try:
        response = httpx.get(_url(path), headers=_headers(), timeout=60.0)
        response.raise_for_status()
        return response.content
    except httpx.HTTPError as exc:
        raise AppError("The stored repository archive could not be retrieved.", status_code=502, code="storage_download_failed") from exc


def delete_archive(path: str) -> None:
    if not enabled():
        return
    try:
        response = httpx.delete(_url(path), headers=_headers(), timeout=30.0)
        if response.status_code not in (200, 204, 404):
            response.raise_for_status()
    except httpx.HTTPError:
        # Cleanup failures should not block project deletion; object lifecycle cleanup can retry.
        return
