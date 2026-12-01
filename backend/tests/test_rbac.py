"""Role checks read the role from the database, not from the token."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.dependencies.auth import AdminDep, get_user_repository
from app.domain.entities.user import User
from app.domain.value_objects.email import Email
from app.domain.value_objects.role import Role
from app.infrastructure.memory.in_memory_user_repository import InMemoryUserRepository
from app.infrastructure.security.password_hasher import Argon2PasswordHasher
from app.main import create_app

CREDENTIALS = {"email": "someone@example.com", "password": "password123"}


def make_user(role: Role) -> User:
    return User.register(
        email=Email(CREDENTIALS["email"]),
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


def test_new_users_are_not_admins() -> None:
    assert make_user(Role.USER).is_admin is False
    assert make_user(Role.ADMIN).is_admin is True
