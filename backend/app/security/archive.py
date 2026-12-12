"""Hardened ZIP extraction for uploaded repositories.

Threat model for an upload from an untrusted AI coding agent:
path traversal, absolute paths, symlinks/hardlinks, device files, duplicate
paths, archive bombs (size, entry count, compression ratio) and partially
extracted debris left behind on failure.
"""

from __future__ import annotations

import shutil
import stat
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from ..constants import CONFIG_EXTENSIONS, DOC_EXTENSIONS, MANIFEST_NAMES, SUPPORTED_LANGUAGES

IGNORE_NAMES = {
    ".git",
    ".hg",
    ".svn",
    "__pycache__",
    "node_modules",
    ".venv",
    "venv",
    "env",
    "dist",
    "build",
    ".pytest_cache",
    ".mypy_cache",
    ".idea",
    ".vscode",
}


class ArchiveError(Exception):
    """Raised when an upload violates an archive safety rule."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass
class ArchiveLimits:
    max_entries: int = 2000
    max_total_bytes: int = 120 * 1024 * 1024
    max_file_bytes: int = 5 * 1024 * 1024
    max_compression_ratio: int = 250


@dataclass
class ExtractedArchive:
    root: Path
    file_count: int = 0
    total_bytes: int = 0
    languages: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


def _normalise(name: str) -> str:
    """Return a safe POSIX relative path or raise ArchiveError."""
    raw = name.replace("\\", "/").strip()
    if not raw or raw in {".", "./"}:
        raise ArchiveError("Archive contains an entry with an empty name.")
    if "\x00" in raw:
        raise ArchiveError("Archive contains a null byte in a file name.")
    if raw.startswith("/") or raw.startswith("~"):
        raise ArchiveError(f"Archive contains an absolute path: {raw!r}.")
    # Windows drive letters and UNC prefixes
    if len(raw) >= 2 and raw[1] == ":":
        raise ArchiveError(f"Archive contains a drive-qualified path: {raw!r}.")
    parts = [p for p in PurePosixPath(raw).parts if p not in {"", "."}]
    if not parts:
        raise ArchiveError("Archive contains an entry with an empty name.")
    if any(p == ".." for p in parts):
        raise ArchiveError(f"Archive contains a path traversal entry: {raw!r}.")
    return "/".join(parts)


def _entry_type(info: zipfile.ZipInfo) -> str:
    mode = info.external_attr >> 16
    if not mode:
        return "file"
    # Archives written by DOS/Windows tooling carry permission bits only
    # (e.g. 0o600) with no file-type bits set; those are ordinary files.
    if stat.S_IFMT(mode) == 0:
        return "file"
    if stat.S_ISLNK(mode):
        return "symlink"
    if stat.S_ISDIR(mode):
        return "dir"
    if stat.S_ISREG(mode):
        return "file"
    return "special"


def inspect_zip(zip_path: Path, limits: ArchiveLimits) -> list[tuple[zipfile.ZipInfo, str]]:
    """Validate every archive member before a single byte is written."""
    try:
        with zipfile.ZipFile(zip_path) as archive:
            infos = archive.infolist()
            if len(infos) > limits.max_entries:
                raise ArchiveError(
                    f"Archive contains {len(infos)} entries; the limit is {limits.max_entries}.",
                    status_code=413,
                )
            seen: set[str] = set()
            plan: list[tuple[zipfile.ZipInfo, str]] = []
            declared_total = 0
            for info in infos:
                kind = _entry_type(info)
                if kind == "symlink":
                    raise ArchiveError(
                        f"Archive contains a symbolic link ({info.filename!r}); links are not allowed."
                    )
                if kind == "special":
                    raise ArchiveError(
                        f"Archive contains a special file ({info.filename!r}); only regular files are allowed."
                    )
                rel = _normalise(info.filename)
                if kind == "dir" or info.is_dir():
                    continue
                key = rel.lower()  # Windows/macOS filesystems are case-insensitive
                if key in seen:
                    raise ArchiveError(f"Archive contains a duplicate path: {rel!r}.")
                seen.add(key)
                if info.file_size > limits.max_file_bytes:
                    raise ArchiveError(
                        f"File {rel!r} is {info.file_size} bytes; the per-file limit is "
                        f"{limits.max_file_bytes} bytes.",
                        status_code=413,
                    )
                if info.compress_size > 0:
                    ratio = info.file_size / max(1, info.compress_size)
                    if ratio > limits.max_compression_ratio and info.file_size > 1024 * 1024:
                        raise ArchiveError(
                            f"File {rel!r} has a suspicious compression ratio ({ratio:.0f}:1).",
                            status_code=413,
                        )
                elif info.file_size > 0:
                    raise ArchiveError(
                        f"File {rel!r} reports data with zero compressed size.", status_code=413
                    )
                declared_total += info.file_size
                if declared_total > limits.max_total_bytes:
                    raise ArchiveError(
                        f"Archive expands to more than {limits.max_total_bytes} bytes.",
                        status_code=413,
                    )
                plan.append((info, rel))
            return plan
    except zipfile.BadZipFile:
        raise ArchiveError("The uploaded file is not a valid ZIP archive.")
    except zipfile.LargeZipFile:
        raise ArchiveError("The uploaded ZIP archive is too large to process.", status_code=413)
    except RuntimeError as exc:  # encrypted / unsupported compression
        raise ArchiveError(f"Archive cannot be read: {exc}") from exc
    except NotImplementedError as exc:
        raise ArchiveError("Archive uses an unsupported compression method.") from exc


def _language_bucket(rel: str) -> str | None:
    path = PurePosixPath(rel)
    suffix = path.suffix.lower()
    name = path.name.lower()
    if suffix in SUPPORTED_LANGUAGES:
        return SUPPORTED_LANGUAGES[suffix]
    if name in MANIFEST_NAMES:
        return "manifest"
    if suffix in CONFIG_EXTENSIONS:
        return "config"
    if suffix in DOC_EXTENSIONS:
        return "documentation"
    return None


def safe_extract_zip(zip_path: Path, destination: Path, limits: ArchiveLimits) -> ExtractedArchive:
    """Validate then stream-extract an archive into ``destination``.

    Nothing is extracted until the whole member list passes validation. On any
    failure the destination is removed so no partial state survives.
    """
    plan = inspect_zip(zip_path, limits)
    destination = destination.resolve()
    destination.mkdir(parents=True, exist_ok=True)
    result = ExtractedArchive(root=destination)
    written_total = 0
    language_counts: dict[str, int] = {}
    unsupported: dict[str, int] = {}

    try:
        with zipfile.ZipFile(zip_path) as archive:
            for info, rel in plan:
                target = (destination / rel).resolve()
                if target != destination and destination not in target.parents:
                    raise ArchiveError(f"Archive entry escapes the extraction root: {rel!r}.")
                if any(part in IGNORE_NAMES for part in PurePosixPath(rel).parts[:-1]):
                    result.skipped.append(rel)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                written = 0
                with archive.open(info) as source, open(target, "wb") as sink:
                    while True:
                        chunk = source.read(256 * 1024)
                        if not chunk:
                            break
                        written += len(chunk)
                        written_total += len(chunk)
                        if written > limits.max_file_bytes:
                            raise ArchiveError(
                                f"File {rel!r} exceeds the per-file size limit.", status_code=413
                            )
                        if written_total > limits.max_total_bytes:
                            raise ArchiveError(
                                "Archive expands beyond the configured size limit.", status_code=413
                            )
                        sink.write(chunk)
                result.file_count += 1
                bucket = _language_bucket(rel)
                if bucket:
                    language_counts[bucket] = language_counts.get(bucket, 0) + 1
                elif PurePosixPath(rel).suffix:
                    ext = PurePosixPath(rel).suffix.lower()
                    unsupported[ext] = unsupported.get(ext, 0) + 1
        result.total_bytes = written_total
    except ArchiveError:
        shutil.rmtree(destination, ignore_errors=True)
        raise
    except (OSError, zipfile.BadZipFile) as exc:
        shutil.rmtree(destination, ignore_errors=True)
        raise ArchiveError(f"Could not extract the archive: {exc}") from exc

    result.languages = [
        {"language": lang, "files": count}
        for lang, count in sorted(language_counts.items(), key=lambda item: (-item[1], item[0]))
    ]
    if unsupported:
        summary = ", ".join(f"{ext} ({count})" for ext, count in sorted(unsupported.items()))
        result.warnings.append(f"Unsupported file types were not parsed: {summary}.")

    # A single top-level directory is the repository root.
    children = sorted(destination.iterdir())
    if len(children) == 1 and children[0].is_dir():
        result.root = children[0]
    return result


def cleanup_tree(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)
