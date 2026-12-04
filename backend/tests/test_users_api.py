"""Profile, password change and settings, against in-memory repositories."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies.auth import (
    get_audit_log,
    get_settings_repository,
    get_user_repository,
)
from app.infrastructure.memory.in_memory_audit_log import InMemoryAuditLog
from app.infrastructure.memory.in_memory_user_repository import InMemoryUserRepository
from app.infrastructure.memory.in_memory_user_settings_repository import (
    InMemoryUserSettingsRepository,
)
from app.main import create_app

CREDENTIALS = {"email": "learner@example.com", "password": "password123"}


@pytest.fixture
def client() -> Iterator[TestClient]:
    app = create_app()
    users = InMemoryUserRepository()
    settings = InMemoryUserSettingsRepository()
    app.dependency_overrides[get_user_repository] = lambda: users
    app.dependency_overrides[get_settings_repository] = lambda: settings
    audit = InMemoryAuditLog()
    app.dependency_overrides[get_audit_log] = lambda: audit

    with TestClient(app) as test_client:
        test_client.post("/api/v1/auth/register", json=CREDENTIALS)
        yield test_client

    app.dependency_overrides.clear()


def auth_header(client: TestClient, password: str = CREDENTIALS["password"]) -> dict[str, str]:
    tokens = client.post(
        "/api/v1/auth/login",
        json={"email": CREDENTIALS["email"], "password": password},
    ).json()
    return {"Authorization": f"Bearer {tokens['access_token']}"}


# --- profile ---------------------------------------------------------------


def test_read_profile(client: TestClient) -> None:
    response = client.get("/api/v1/users/me", headers=auth_header(client))

    assert response.status_code == 200
    assert response.json()["email"] == CREDENTIALS["email"]


def test_profile_endpoints_require_a_token(client: TestClient) -> None:
    assert client.get("/api/v1/users/me").status_code == 401
    assert client.patch("/api/v1/users/me", json={"full_name": "x"}).status_code == 401
    assert client.get("/api/v1/users/me/settings").status_code == 401
    assert (
        client.post(
            "/api/v1/users/me/password",
            json={"current_password": "a", "new_password": "password999"},
        ).status_code
        == 401
    )


def test_rename_profile(client: TestClient) -> None:
    response = client.patch(
        "/api/v1/users/me",
        headers=auth_header(client),
        json={"full_name": "  Nguyet  "},
    )

    assert response.status_code == 200
    assert response.json()["full_name"] == "Nguyet"


# --- password --------------------------------------------------------------


def test_change_password_requires_the_current_one(client: TestClient) -> None:
    response = client.post(
        "/api/v1/users/me/password",
        headers=auth_header(client),
        json={"current_password": "not-the-password", "new_password": "brand-new-pass"},
    )

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "INVALID_CREDENTIALS"


def test_change_password_then_log_in_with_the_new_one(client: TestClient) -> None:
    changed = client.post(
        "/api/v1/users/me/password",
        headers=auth_header(client),
        json={"current_password": CREDENTIALS["password"], "new_password": "brand-new-pass"},
    )
    assert changed.status_code == 204

    old = client.post("/api/v1/auth/login", json=CREDENTIALS)
    assert old.status_code == 401

    new = client.post(
        "/api/v1/auth/login",
        json={"email": CREDENTIALS["email"], "password": "brand-new-pass"},
    )
    assert new.status_code == 200


def test_tokens_issued_before_the_change_stop_working(client: TestClient) -> None:
    headers = auth_header(client)

    client.post(
        "/api/v1/users/me/password",
        headers=headers,
        json={"current_password": CREDENTIALS["password"], "new_password": "brand-new-pass"},
    )

    assert client.get("/api/v1/users/me", headers=headers).status_code == 401


# --- settings --------------------------------------------------------------


def test_settings_have_defaults(client: TestClient) -> None:
    response = client.get("/api/v1/users/me/settings", headers=auth_header(client))

    assert response.status_code == 200
    assert response.json() == {"playback_speed": 1.0, "difficulty": "normal"}


def test_update_settings(client: TestClient) -> None:
    response = client.put(
        "/api/v1/users/me/settings",
        headers=auth_header(client),
        json={"playback_speed": 0.75, "difficulty": "hard"},
    )

    assert response.status_code == 200
    assert response.json() == {"playback_speed": 0.75, "difficulty": "hard"}


@pytest.mark.parametrize(
    "payload",
    [
        {"playback_speed": 3.0, "difficulty": "hard"},
        {"playback_speed": 0.1, "difficulty": "hard"},
        {"playback_speed": 1.0, "difficulty": "impossible"},
    ],
)
def test_invalid_settings_are_rejected(client: TestClient, payload: dict) -> None:
    response = client.put("/api/v1/users/me/settings", headers=auth_header(client), json=payload)

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "VALIDATION_ERROR"
