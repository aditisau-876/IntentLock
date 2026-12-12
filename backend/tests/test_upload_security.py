"""Upload security: traversal, symlinks, bombs, duplicates, cleanup."""

from __future__ import annotations

import io
import os
import zipfile
from pathlib import Path

import pytest

from app.security.archive import ArchiveError, ArchiveLimits, safe_extract_zip
from tests.conftest import make_zip, upload_repository


def _limits(**overrides) -> ArchiveLimits:
    base = dict(
        max_entries=50,
        max_total_bytes=1024 * 1024,
        max_file_bytes=256 * 1024,
        max_compression_ratio=250,
    )
    base.update(overrides)
    return ArchiveLimits(**base)


def _zip_with(entries: list[tuple[str, bytes]], *, symlink: str | None = None) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries:
            archive.writestr(name, data)
        if symlink:
            info = zipfile.ZipInfo(symlink)
            info.create_system = 3
            info.external_attr = (0o120777 << 16)
            archive.writestr(info, "target")
    return buffer.getvalue()


@pytest.mark.parametrize(
    "name",
    ["../escape.py", "../../etc/passwd", "/absolute.py", "C:/windows/system32/x.py", "a/../../b.py"],
)
def test_path_traversal_is_rejected(tmp_path: Path, name: str):
    payload = _zip_with([(name, b"x = 1\n")])
    archive = tmp_path / "bad.zip"
    archive.write_bytes(payload)
    with pytest.raises(ArchiveError) as excinfo:
        safe_extract_zip(archive, tmp_path / "out", _limits())
    assert "path" in str(excinfo.value).lower()
    assert not (tmp_path / "out").exists()


def test_symlink_entries_are_rejected(tmp_path: Path):
    payload = _zip_with([("ok.py", b"x = 1\n")], symlink="link.py")
    archive = tmp_path / "link.zip"
    archive.write_bytes(payload)
    with pytest.raises(ArchiveError) as excinfo:
        safe_extract_zip(archive, tmp_path / "out", _limits())
    assert "symbolic link" in str(excinfo.value).lower()


def test_duplicate_paths_are_rejected(tmp_path: Path):
    payload = _zip_with([("app.py", b"a = 1\n"), ("APP.py", b"b = 2\n")])
    archive = tmp_path / "dup.zip"
    archive.write_bytes(payload)
    with pytest.raises(ArchiveError) as excinfo:
        safe_extract_zip(archive, tmp_path / "out", _limits())
    assert "duplicate" in str(excinfo.value).lower()


def test_entry_count_limit(tmp_path: Path):
    payload = _zip_with([(f"file_{index}.py", b"x = 1\n") for index in range(10)])
    archive = tmp_path / "many.zip"
    archive.write_bytes(payload)
    with pytest.raises(ArchiveError) as excinfo:
        safe_extract_zip(archive, tmp_path / "out", _limits(max_entries=5))
    assert "entries" in str(excinfo.value).lower()


def test_per_file_size_limit(tmp_path: Path):
    payload = _zip_with([("big.py", b"x" * 5000)])
    archive = tmp_path / "big.zip"
    archive.write_bytes(payload)
    with pytest.raises(ArchiveError) as excinfo:
        safe_extract_zip(archive, tmp_path / "out", _limits(max_file_bytes=1000))
    assert "per-file" in str(excinfo.value).lower()


def test_total_expansion_limit(tmp_path: Path):
    payload = _zip_with([(f"f{index}.py", b"x" * 4000) for index in range(10)])
    archive = tmp_path / "total.zip"
    archive.write_bytes(payload)
    with pytest.raises(ArchiveError) as excinfo:
        safe_extract_zip(
            archive, tmp_path / "out", _limits(max_file_bytes=5000, max_total_bytes=8000)
        )
    assert "expands" in str(excinfo.value).lower() or "limit" in str(excinfo.value).lower()


def test_compression_ratio_bomb_is_rejected(tmp_path: Path):
    payload = _zip_with([("bomb.txt", b"\0" * (3 * 1024 * 1024))])
    archive = tmp_path / "bomb.zip"
    archive.write_bytes(payload)
    with pytest.raises(ArchiveError) as excinfo:
        safe_extract_zip(
            archive,
            tmp_path / "out",
            _limits(max_file_bytes=5 * 1024 * 1024, max_total_bytes=8 * 1024 * 1024),
        )
    assert "ratio" in str(excinfo.value).lower()


def test_invalid_archive_is_rejected(tmp_path: Path):
    archive = tmp_path / "not.zip"
    archive.write_bytes(b"this is not a zip file")
    with pytest.raises(ArchiveError) as excinfo:
        safe_extract_zip(archive, tmp_path / "out", _limits())
    assert "valid zip" in str(excinfo.value).lower()


def test_successful_extraction_reports_languages_and_root(tmp_path: Path):
    payload = _zip_with(
        [
            ("project/reset.py", b"def f():\n    return 1\n"),
            ("project/tests/test_reset.py", b"def test_f():\n    assert True\n"),
            ("project/README.md", b"# hi\n"),
            ("project/package.json", b"{}\n"),
        ]
    )
    archive = tmp_path / "ok.zip"
    archive.write_bytes(payload)
    result = safe_extract_zip(archive, tmp_path / "out", _limits())
    assert result.file_count == 4
    assert result.root.name == "project"
    languages = {item["language"]: item["files"] for item in result.languages}
    assert languages["python"] == 2
    assert languages["documentation"] == 1
    assert languages["manifest"] == 1


def test_api_rejects_non_zip(auth_client):
    response = auth_client.post("/api/projects", json={"name": "Upload test"})
    project_id = response.json()["id"]
    response = auth_client.post(
        f"/api/projects/{project_id}/repository",
        files={"file": ("repo.tar.gz", b"nope", "application/gzip")},
    )
    assert response.status_code == 400
    assert ".zip" in response.json()["detail"]


def test_api_rejects_traversal_archive(auth_client):
    project_id = auth_client.post("/api/projects", json={"name": "Traversal test"}).json()["id"]
    payload = _zip_with([("../evil.py", b"print('pwned')\n")])
    response = upload_repository(auth_client, project_id, payload, "evil.zip")
    assert response.status_code == 400
    assert response.json()["code"] == "unsafe_archive"


def test_api_rejects_duplicate_archive(auth_client):
    project_id = auth_client.post("/api/projects", json={"name": "Duplicate test"}).json()["id"]
    payload = _zip_with([("a.py", b"a=1\n"), ("A.py", b"a=2\n")])
    response = upload_repository(auth_client, project_id, payload, "dup.zip")
    assert response.status_code == 400


def test_api_cleans_up_after_failed_upload(auth_client, tmp_path: Path):
    from app.config import settings

    project_id = auth_client.post("/api/projects", json={"name": "Cleanup test"}).json()["id"]
    payload = _zip_with([("../evil.py", b"x=1\n")])
    upload_repository(auth_client, project_id, payload, "evil.zip")
    project_dir = Path(settings.upload_dir) / project_id
    assert not project_dir.exists() or not any(project_dir.iterdir())


def test_api_rejects_oversized_archive(auth_client, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "max_upload_bytes", 1024)
    project_id = auth_client.post("/api/projects", json={"name": "Size test"}).json()["id"]
    incompressible = os.urandom(6000)
    response = upload_repository(
        auth_client, project_id, make_zip({"blob.bin": incompressible}), "big.zip"
    )
    assert response.status_code == 413


def test_upload_creates_a_new_version(auth_client):
    project_id = auth_client.post("/api/projects", json={"name": "Version test"}).json()["id"]
    first = upload_repository(auth_client, project_id, make_zip({"a.py": "x = 1\n"}))
    second = upload_repository(auth_client, project_id, make_zip({"a.py": "x = 2\n"}))
    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["version_number"] == 1
    assert second.json()["version_number"] == 2
    repository = auth_client.get(f"/api/projects/{project_id}/repository").json()
    assert repository["latest_version"]["version_number"] == 2
    assert len(repository["versions"]) == 2


def test_version_retention_keeps_latest_three(auth_client):
    project_id = auth_client.post("/api/projects", json={"name": "Retention test"}).json()["id"]
    for value in range(4):
        response = upload_repository(auth_client, project_id, make_zip({"a.py": f"x = {value}\n"}))
        assert response.status_code == 201, response.text
    versions = auth_client.get(f"/api/projects/{project_id}/repository/versions").json()
    assert [item["version_number"] for item in versions] == [2, 3, 4]


def test_failed_version_commit_cleans_new_archive_and_preserves_previous(auth_client, monkeypatch):
    from sqlalchemy.orm import Session
    from app.config import settings

    project_id = auth_client.post("/api/projects", json={"name": "Commit rollback test"}).json()["id"]
    first = upload_repository(auth_client, project_id, make_zip({"a.py": "x = 1\n"}))
    assert first.status_code == 201

    original_commit = Session.commit
    failed = {"done": False}

    def fail_once(self):
        if not failed["done"]:
            failed["done"] = True
            raise RuntimeError("simulated database failure")
        return original_commit(self)

    monkeypatch.setattr(Session, "commit", fail_once)
    second = upload_repository(auth_client, project_id, make_zip({"a.py": "x = 2\n"}))
    assert second.status_code == 500
    assert second.json()["code"] == "repository_commit_failed"
    monkeypatch.setattr(Session, "commit", original_commit)

    versions = auth_client.get(f"/api/projects/{project_id}/repository/versions").json()
    assert [item["version_number"] for item in versions] == [1]
    project_dir = Path(settings.upload_dir) / project_id / "v2"
    assert not project_dir.exists()
