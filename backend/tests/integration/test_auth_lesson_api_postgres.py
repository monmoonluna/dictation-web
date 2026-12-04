"""HTTP-to-PostgreSQL integration tests for Auth and the lesson library.

Skipped unless TEST_DATABASE_URL points at a disposable database.
"""

import asyncio
import os
from collections.abc import AsyncIterator, Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.infrastructure.database import models  # noqa: F401 (registers every model)
from app.infrastructure.database.base import Base
from app.infrastructure.database.session import get_db
from app.main import create_app

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set"),
]


@pytest.fixture
def postgres_api_client() -> Iterator[TestClient]:
    engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)

    async def reset_database() -> None:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.drop_all)
            await connection.run_sync(Base.metadata.create_all)

    asyncio.run(reset_database())
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    async def override_get_db() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    app = create_app()
    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.clear()
        asyncio.run(engine.dispose())


def register_and_login(client: TestClient, email: str) -> tuple[str, str]:
    credentials = {"email": email, "password": "password123"}
    registered = client.post("/api/v1/auth/register", json=credentials)
    assert registered.status_code == 201, registered.text

    logged_in = client.post("/api/v1/auth/login", json=credentials)
    assert logged_in.status_code == 200, logged_in.text
    return registered.json()["id"], logged_in.json()["access_token"]


def test_auth_requests_persist_users_through_http(postgres_api_client: TestClient) -> None:
    client = postgres_api_client
    email = "postgres-auth@example.com"
    user_id, access_token = register_and_login(client, email)

    profile = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert profile.status_code == 200, profile.text
    assert profile.json()["id"] == user_id


def test_lesson_crud_persists_through_http(postgres_api_client: TestClient) -> None:
    client = postgres_api_client
    user_id, access_token = register_and_login(client, "postgres-lesson@example.com")
    headers = {"Authorization": f"Bearer {access_token}"}

    created = client.post(
        "/api/v1/lessons",
        headers=headers,
        json={
            "title": "Postgres lesson",
            "source_type": "youtube",
            "media_path": "https://youtube.com/watch?v=fixture",
        },
    )
    assert created.status_code == 201, created.text
    lesson_id = created.json()["id"]

    read = client.get(f"/api/v1/lessons/{lesson_id}", headers=headers)
    assert read.status_code == 200, read.text
    assert read.json()["title"] == "Postgres lesson"

    updated = client.patch(
        f"/api/v1/lessons/{lesson_id}",
        headers=headers,
        json={"title": "Updated lesson"},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["title"] == "Updated lesson"

    deleted = client.delete(f"/api/v1/lessons/{lesson_id}", headers=headers)
    assert deleted.status_code == 204
    missing = client.get(f"/api/v1/lessons/{lesson_id}", headers=headers)
    assert missing.status_code == 404
