"""Test configuration.

Environment variables are set before any application import so the engine,
settings and schema all point at an isolated temporary database.
"""

from __future__ import annotations

import io
import os
import shutil
import tempfile
import uuid
import zipfile
from pathlib import Path

import pytest

TEMP_ROOT = Path(tempfile.mkdtemp(prefix="intentlock-tests-"))
os.environ["DATABASE_URL"] = f"sqlite:///{(TEMP_ROOT / 'test.db').as_posix()}"
os.environ["UPLOAD_DIR"] = str(TEMP_ROOT / "uploads")
os.environ["AUTH_ENABLED"] = "true"
os.environ["AUTO_CREATE_SCHEMA"] = "true"
os.environ["ENABLE_DOCKER_TESTS"] = "false"
os.environ["LLM_BASE_URL"] = ""
os.environ["LLM_API_KEY"] = ""
os.environ["LLM_MODEL"] = ""
os.environ["ANALYSIS_MAX_FILES"] = "500"

from fastapi.testclient import TestClient  # noqa: E402

from app.db import SessionLocal, engine, init_db  # noqa: E402
from app.main import app  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]
BENCHMARKS = REPO_ROOT / "benchmarks"
DEMO_REQUIREMENT = (
    "Implement secure password reset with email verification, expiring tokens, "
    "one-time token usage, hashed password storage, and rejection of invalid tokens."
)


def pytest_sessionfinish(session, exitstatus):  # noqa: ARG001
    engine.dispose()
    shutil.rmtree(TEMP_ROOT, ignore_errors=True)


@pytest.fixture(scope="session", autouse=True)
def _schema():
    init_db()
    yield


@pytest.fixture()
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def db_session():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def register(client: TestClient, email: str | None = None, password: str = "Sup3r-secret-pass") -> dict:
    email = email or f"user-{uuid.uuid4().hex[:10]}@example.com"
    response = client.post(
        "/api/auth/register",
        json={"email": email, "password": password, "name": "Test User"},
    )
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture()
def auth_client(client: TestClient):
    payload = register(client)
    client.headers.update({"Authorization": f"Bearer {payload['token']}"})
    client.user = payload["user"]  # type: ignore[attr-defined]
    return client


def make_zip(files: dict[str, str | bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            data = content.encode("utf-8") if isinstance(content, str) else content
            archive.writestr(name, data)
    return buffer.getvalue()


def zip_directory(path: Path) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for item in sorted(path.rglob("*")):
            if item.is_dir() or "__pycache__" in item.parts:
                continue
            archive.write(item, item.relative_to(path).as_posix())
    return buffer.getvalue()


def create_project(client: TestClient, name: str = "Password reset verification") -> dict:
    response = client.post("/api/projects", json={"name": name, "description": "test project"})
    assert response.status_code == 201, response.text
    return response.json()


def create_requirement(client: TestClient, project_id: str, description: str = DEMO_REQUIREMENT) -> dict:
    response = client.post(
        f"/api/projects/{project_id}/requirements",
        json={"description": description, "title": "Password reset"},
    )
    assert response.status_code == 201, response.text
    return response.json()


def compile_requirement(client: TestClient, project_id: str, use_llm: bool = False) -> dict:
    response = client.post(
        f"/api/projects/{project_id}/compile", json={"use_llm": use_llm}
    )
    assert response.status_code == 200, response.text
    return response.json()


def upload_repository(client: TestClient, project_id: str, payload: bytes, name: str = "repo.zip"):
    return client.post(
        f"/api/projects/{project_id}/repository",
        files={"file": (name, payload, "application/zip")},
    )


@pytest.fixture()
def prepared_project(auth_client: TestClient):
    """A project with a compiled requirement and the corrected benchmark uploaded."""
    project = create_project(auth_client)
    create_requirement(auth_client, project["id"])
    compile_requirement(auth_client, project["id"])
    payload = zip_directory(BENCHMARKS / "corrected")
    upload = upload_repository(auth_client, project["id"], payload)
    assert upload.status_code == 201, upload.text
    analyze = auth_client.post(f"/api/projects/{project['id']}/analyze")
    assert analyze.status_code == 200, analyze.text
    return project
