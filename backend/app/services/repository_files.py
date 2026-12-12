"""Restore a repository extraction cache from its private Supabase Storage archive."""
from __future__ import annotations

from pathlib import Path

from ..config import settings
from ..errors import AppError
from ..models import RepositoryVersion
from ..security.archive import ArchiveError, ArchiveLimits, safe_extract_zip
from . import supabase_storage


def ensure_repository_root(version: RepositoryVersion, project_id: str) -> Path:
    root = Path(version.root_path)
    if root.is_dir():
        return root
    if not version.storage_path or not supabase_storage.enabled():
        raise AppError("The uploaded repository is no longer available. Upload it again.", status_code=409, code="repository_missing")
    project_dir = Path(settings.upload_dir) / project_id / f"v{version.version_number}"
    project_dir.mkdir(parents=True, exist_ok=True)
    archive_path = project_dir / "restore.zip"
    archive_path.write_bytes(supabase_storage.download_archive(version.storage_path))
    limits = ArchiveLimits(max_entries=settings.max_archive_entries,
                           max_total_bytes=settings.max_extracted_bytes,
                           max_file_bytes=settings.max_single_file_bytes,
                           max_compression_ratio=settings.max_compression_ratio)
    try:
        extracted = safe_extract_zip(archive_path, project_dir / "repo", limits)
    except ArchiveError as exc:
        raise AppError("Stored repository archive failed security validation.", status_code=422, code="stored_archive_invalid") from exc
    finally:
        archive_path.unlink(missing_ok=True)
    version.root_path = str(extracted.root)
    return extracted.root
