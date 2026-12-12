"""Authentication: hashing, sessions, ownership isolation."""

from __future__ import annotations

from app.security.passwords import hash_password, verify_password
from tests.conftest import register


def test_password_hashing_roundtrip():
    digest = hash_password("Sup3r-secret-pass")
    assert digest.startswith("pbkdf2_sha256$")
    assert "Sup3r-secret-pass" not in digest
    assert verify_password("Sup3r-secret-pass", digest) is True
    assert verify_password("wrong", digest) is False


def test_password_hashes_are_salted():
    assert hash_password("same-password") != hash_password("same-password")


def test_verify_password_rejects_malformed_hash():
    assert verify_password("x", "not-a-hash") is False
    assert verify_password("x", "") is False


def test_register_login_and_me(client):
    payload = register(client, "auth-flow@example.com", "Sup3r-secret-pass")
    assert payload["user"]["email"] == "auth-flow@example.com"
    assert "password" not in payload["user"]

    token = payload["token"]
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["email"] == "auth-flow@example.com"

    login = client.post(
        "/api/auth/login",
        json={"email": "auth-flow@example.com", "password": "Sup3r-secret-pass"},
    )
    assert login.status_code == 200
    assert login.json()["token"]


def test_wrong_password_is_rejected(client):
    register(client, "wrong-pass@example.com", "Sup3r-secret-pass")
    response = client.post(
        "/api/auth/login",
        json={"email": "wrong-pass@example.com", "password": "not-the-password"},
    )
    assert response.status_code == 401
    assert response.json()["code"] == "unauthorized"


def test_duplicate_email_is_rejected(client):
    register(client, "duplicate@example.com")
    response = client.post(
        "/api/auth/register",
        json={"email": "duplicate@example.com", "password": "Sup3r-secret-pass"},
    )
    assert response.status_code == 409


def test_weak_password_is_rejected(client):
    response = client.post(
        "/api/auth/register", json={"email": "weak@example.com", "password": "short"}
    )
    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"


def test_invalid_email_is_rejected(client):
    response = client.post(
        "/api/auth/register", json={"email": "not-an-email", "password": "Sup3r-secret-pass"}
    )
    assert response.status_code == 422


def test_protected_endpoints_require_auth(client):
    response = client.get("/api/projects")
    assert response.status_code == 401
    assert response.json()["code"] == "unauthorized"


def test_logout_invalidates_the_session(client):
    payload = register(client)
    headers = {"Authorization": f"Bearer {payload['token']}"}
    assert client.get("/api/auth/me", headers=headers).status_code == 200
    assert client.post("/api/auth/logout", headers=headers).status_code == 204
    assert client.get("/api/auth/me", headers=headers).status_code == 401


def test_projects_are_isolated_between_users(client):
    alice = register(client, "alice@example.com")
    bob = register(client, "bob@example.com")

    alice_headers = {"Authorization": f"Bearer {alice['token']}"}
    bob_headers = {"Authorization": f"Bearer {bob['token']}"}

    project = create_project(
        client, "Alice private project"
    ) if False else None  # placeholder to keep import used
    response = client.post(
        "/api/projects",
        json={"name": "Alice private project"},
        headers=alice_headers,
    )
    assert response.status_code == 201
    project_id = response.json()["id"]

    assert client.get(f"/api/projects/{project_id}", headers=alice_headers).status_code == 200
    # Bob must not even learn that the project exists.
    hidden = client.get(f"/api/projects/{project_id}", headers=bob_headers)
    assert hidden.status_code == 404

    bob_projects = client.get("/api/projects", headers=bob_headers).json()
    assert all(item["id"] != project_id for item in bob_projects)

    assert client.delete(f"/api/projects/{project_id}", headers=bob_headers).status_code == 404
    assert client.get(f"/api/projects/{project_id}", headers=alice_headers).status_code == 200


def test_session_endpoint_reports_state(client):
    payload = register(client)
    anonymous = client.get("/api/auth/session").json()
    assert anonymous["auth_enabled"] is True
    assert anonymous["authenticated"] is False
    authenticated = client.get(
        "/api/auth/session", headers={"Authorization": f"Bearer {payload['token']}"}
    ).json()
    assert authenticated["authenticated"] is True
    assert authenticated["user"]["email"] == payload["user"]["email"]


def test_invalid_token_is_rejected(client):
    response = client.get("/api/auth/me", headers={"Authorization": "Bearer not-a-real-token"})
    assert response.status_code == 401
