"""Role checks read the role from the database, not from the token."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.dependencies.auth import AdminDep, get_audit_log, get_jwt_service, get_user_repository
from app.domain.entities.user import User
from app.domain.value_objects.email import Email
from app.domain.value_objects.role import Role
from app.infrastructure.config.settings import Settings
from app.infrastructure.memory.in_memory_audit_log import InMemoryAuditLog
from app.infrastructure.memory.in_memory_user_repository import InMemoryUserRepository
from app.infrastructure.security.jwt_service import JWTService
from app.infrastructure.security.password_hasher import Argon2PasswordHasher
from app.main import create_app

CREDENTIALS = {"email": "someone@example.com", "password": "password123"}


def make_user(role: Role, email: str = CREDENTIALS["email"]) -> User:
    return User.register(
        email=Email(email),
        password_hash=Argon2PasswordHasher().hash(CREDENTIALS["password"]),
        role=role,
    )


@pytest.fixture
def admin_app():
    app = create_app()

    @app.get("/api/v1/admin-only")
    async def admin_only(_: AdminDep) -> dict[str, str]:
        return {"ok": "true"}

    return app


def login(client: TestClient) -> str:
    response = client.post("/api/v1/auth/login", json=CREDENTIALS)
    return response.json()["access_token"]


def client_for(app: FastAPI, user: User) -> TestClient:
    repository = InMemoryUserRepository([user])
    app.dependency_overrides[get_user_repository] = lambda: repository
    return TestClient(app)


def test_admin_route_accepts_an_admin(admin_app) -> None:
    client = client_for(admin_app, make_user(Role.ADMIN))
    token = login(client)

    response = client.get("/api/v1/admin-only", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 200


def test_admin_route_rejects_a_plain_user(admin_app) -> None:
    client = client_for(admin_app, make_user(Role.USER))
    token = login(client)

    response = client.get("/api/v1/admin-only", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "FORBIDDEN"


def test_demoting_a_user_takes_effect_on_the_existing_token(admin_app) -> None:
    """The whole reason role is not a JWT claim."""
    user = make_user(Role.ADMIN)
    client = client_for(admin_app, user)
    token = login(client)

    assert (
        client.get("/api/v1/admin-only", headers={"Authorization": f"Bearer {token}"}).status_code
        == 200
    )

    user.role = Role.USER

    assert (
        client.get("/api/v1/admin-only", headers={"Authorization": f"Bearer {token}"}).status_code
        == 403
    )


def test_locking_a_user_rejects_their_existing_access_and_refresh_tokens() -> None:
    admin = make_user(Role.ADMIN, "admin@example.com")
    learner = make_user(Role.USER, "learner@example.com")
    users = InMemoryUserRepository([admin, learner])
    app = create_app()
    app.dependency_overrides[get_user_repository] = lambda: users
    app.dependency_overrides[get_audit_log] = lambda: InMemoryAuditLog()
    client = TestClient(app)
    admin_token = login_with(client, "admin@example.com")
    learner_tokens = client.post(
        "/api/v1/auth/login",
        json={"email": "learner@example.com", "password": CREDENTIALS["password"]},
    ).json()

    locked = client.patch(
        f"/api/v1/admin/users/{learner.id}",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"is_active": False},
    )
    existing_access = client.get(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {learner_tokens['access_token']}"},
    )
    existing_refresh = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": learner_tokens["refresh_token"]},
    )

    assert locked.status_code == 200
    assert existing_access.status_code == 401
    assert existing_access.json()["detail"]["code"] == "INVALID_TOKEN"
    assert existing_refresh.status_code == 403
    assert existing_refresh.json()["detail"]["code"] == "USER_INACTIVE"


def test_an_expired_access_token_is_401_at_the_api_boundary() -> None:
    user = make_user(Role.USER)
    service = JWTService(
        Settings(
            database_url="postgresql+asyncpg://test:test@localhost/test",
            secret_key="unit-test-secret-at-least-32-bytes-long",
            access_token_expire_minutes=-1,
        )
    )
    token = service.create_access_token(user.id)
    app = create_app()
    app.dependency_overrides[get_user_repository] = lambda: InMemoryUserRepository([user])
    app.dependency_overrides[get_jwt_service] = lambda: service

    response = TestClient(app).get(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "INVALID_TOKEN"
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_new_users_are_not_admins() -> None:
    assert make_user(Role.USER).is_admin is False
    assert make_user(Role.ADMIN).is_admin is True


def login_with(client: TestClient, email: str) -> str:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": CREDENTIALS["password"]},
    )
    assert response.status_code == 200, response.text
    return response.json()["access_token"]
