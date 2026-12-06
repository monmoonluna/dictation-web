"""End-to-end API flow against the in-memory repository (no database)."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies.auth import get_audit_log, get_user_repository
from app.infrastructure.memory.in_memory_audit_log import InMemoryAuditLog
from app.infrastructure.memory.in_memory_user_repository import InMemoryUserRepository
from app.main import create_app

CREDENTIALS = {"email": "learner@example.com", "password": "password123"}


@pytest.fixture
def auth_client() -> Iterator[TestClient]:
    app = create_app()
    repository = InMemoryUserRepository()
    audit = InMemoryAuditLog()
    app.state.audit_log = audit
    app.dependency_overrides[get_user_repository] = lambda: repository
    app.dependency_overrides[get_audit_log] = lambda: audit

    with TestClient(app) as client:
        yield client

    app.dependency_overrides.clear()


def test_register_login_and_read_profile(auth_client: TestClient) -> None:
    registered = auth_client.post("/api/v1/auth/register", json=CREDENTIALS)
    assert registered.status_code == 201, registered.text
    assert registered.json()["email"] == CREDENTIALS["email"]
    assert "password" not in registered.text

    logged_in = auth_client.post("/api/v1/auth/login", json=CREDENTIALS)
    assert logged_in.status_code == 200, logged_in.text
    tokens = logged_in.json()
    assert tokens["token_type"] == "bearer"

    profile = auth_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert profile.status_code == 200
    assert profile.json()["email"] == CREDENTIALS["email"]


def test_duplicate_registration_returns_409(auth_client: TestClient) -> None:
    auth_client.post("/api/v1/auth/register", json=CREDENTIALS)
    again = auth_client.post("/api/v1/auth/register", json=CREDENTIALS)

    assert again.status_code == 409
    assert again.json()["detail"]["code"] == "EMAIL_ALREADY_EXISTS"


def test_short_password_is_rejected(auth_client: TestClient) -> None:
    response = auth_client.post(
        "/api/v1/auth/register",
        json={"email": "a@b.co", "password": "short"},
    )

    assert response.status_code == 422


def test_wrong_password_returns_401(auth_client: TestClient) -> None:
    auth_client.post("/api/v1/auth/register", json=CREDENTIALS)

    response = auth_client.post(
        "/api/v1/auth/login",
        json={"email": CREDENTIALS["email"], "password": "not-the-password"},
    )

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "INVALID_CREDENTIALS"
    [entry] = auth_client.app.state.audit_log.entries
    assert entry.action.value == "auth.login_failed"
    assert entry.target_label == CREDENTIALS["email"]


def test_unknown_email_gives_the_same_answer(auth_client: TestClient) -> None:
    auth_client.post("/api/v1/auth/register", json=CREDENTIALS)

    wrong_password = auth_client.post(
        "/api/v1/auth/login",
        json={"email": CREDENTIALS["email"], "password": "not-the-password"},
    )
    unknown_email = auth_client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@example.com", "password": "password123"},
    )

    assert wrong_password.status_code == unknown_email.status_code
    assert wrong_password.json() == unknown_email.json()


def test_me_requires_a_token(auth_client: TestClient) -> None:
    assert auth_client.get("/api/v1/auth/me").status_code == 401


def test_refresh_token_is_not_accepted_on_me(auth_client: TestClient) -> None:
    auth_client.post("/api/v1/auth/register", json=CREDENTIALS)
    tokens = auth_client.post("/api/v1/auth/login", json=CREDENTIALS).json()

    response = auth_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {tokens['refresh_token']}"},
    )

    assert response.status_code == 401


def test_refresh_endpoint_returns_a_new_pair(auth_client: TestClient) -> None:
    auth_client.post("/api/v1/auth/register", json=CREDENTIALS)
    tokens = auth_client.post("/api/v1/auth/login", json=CREDENTIALS).json()

    response = auth_client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": tokens["refresh_token"]},
    )

    assert response.status_code == 200
    assert response.json()["access_token"]
