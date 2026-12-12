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
os.environ["SUPABASE_URL"] = "https://unit-test.supabase.co"
os.environ["SUPABASE_ANON_KEY"] = "unit-test-anon-key"
os.environ["SUPABASE_SERVICE_ROLE_KEY"] = ""
os.environ["AUTO_CREATE_SCHEMA"] = "true"
os.environ["ENABLE_DOCKER_TESTS"] = "false"
os.environ["LLM_BASE_URL"] = ""
os.environ["LLM_API_KEY"] = ""
os.environ["LLM_MODEL"] = ""
os.environ["ANALYSIS_MAX_FILES"] = "500"

from fastapi.testclient import TestClient  # noqa: E402

from app.db import SessionLocal, engine, init_db  # noqa: E402
from app.main import app  # noqa: E402
from app.services import supabase_auth  # noqa: E402
from app.errors import AuthError, ConflictError  # noqa: E402

_FAKE_USERS = {}
_FAKE_TOKENS = {}

def _fake_signup(email: str, password: str, name: str):
    if email in _FAKE_USERS:
        raise ConflictError("An account with this email already exists.")
    user = {"id": str(uuid.uuid4()), "email": email, "user_metadata": {"name": name}}
    _FAKE_USERS[email] = {"password": password, "user": user}
    token = uuid.uuid4().hex
    _FAKE_TOKENS[token] = user
    return {"token": token, "refresh_token": f"refresh-{user['id']}", "expires_at": int(__import__("time").time()) + 3600, "user": user}

def _fake_signin(email: str, password: str):
    record = _FAKE_USERS.get(email)
    if not record or record["password"] != password:
        raise AuthError("Incorrect email or password.")
    token = uuid.uuid4().hex
    _FAKE_TOKENS[token] = record["user"]
    return {"token": token, "refresh_token": f"refresh-{record['user']['id']}", "expires_at": int(__import__("time").time()) + 3600, "user": record["user"]}

def _fake_refresh(refresh_token: str):
    # Tests use a stable opaque refresh token paired with each access token.
    for token, user in list(_FAKE_TOKENS.items()):
        if refresh_token == f"refresh-{user['id']}":
            next_token = uuid.uuid4().hex
            _FAKE_TOKENS[next_token] = user
            return {"token": next_token, "refresh_token": refresh_token, "expires_at": int(__import__("time").time()) + 3600, "user": user}
    raise AuthError("Invalid refresh token.")

def _fake_get_user(token: str):
    if token not in _FAKE_TOKENS:
        raise AuthError("Invalid or expired Supabase session.")
    return _FAKE_TOKENS[token]

def _fake_signout(token: str):
    _FAKE_TOKENS.pop(token, None)

def _fake_recovery(email: str, redirect_to: str | None = None):
    return {"message": "recovery email queued"}

def _fake_update_password(token: str, password: str):
    if token not in _FAKE_TOKENS:
        raise AuthError("Invalid recovery session.")
    user = _FAKE_TOKENS[token]
    _FAKE_USERS[user["email"]]["password"] = password
    return user

@pytest.fixture(autouse=True)
def _mock_supabase_auth(monkeypatch):
    _FAKE_USERS.clear(); _FAKE_TOKENS.clear()
    monkeypatch.setattr(supabase_auth, "signup", _fake_signup)
    monkeypatch.setattr(supabase_auth, "signin", _fake_signin)
    monkeypatch.setattr(supabase_auth, "get_user", _fake_get_user)
    monkeypatch.setattr(supabase_auth, "refresh", _fake_refresh)
    monkeypatch.setattr(supabase_auth, "signout", _fake_signout)
    monkeypatch.setattr(supabase_auth, "request_password_recovery", _fake_recovery)
    monkeypatch.setattr(supabase_auth, "update_password", _fake_update_password)


@pytest.fixture(autouse=True)
def _mock_supabase_storage(monkeypatch):
    """Simulate private Supabase Storage without making network requests."""
    from app.services import supabase_storage

    monkeypatch.setattr(supabase_storage, "enabled", lambda: True)
    monkeypatch.setattr(supabase_storage, "upload_archive", lambda path, content: None)
    monkeypatch.setattr(supabase_storage, "delete_archive", lambda path: None)    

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
