"""Integration test: the demo seed script against a real PostgreSQL (task 9.4).

Skipped unless TEST_DATABASE_URL points at a disposable database.
"""

import os

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.domain.value_objects.password_hash import PasswordHash
from app.infrastructure.database.base import Base
from app.infrastructure.database.models import LessonModel, UserModel
from app.infrastructure.security.password_hasher import Argon2PasswordHasher
from scripts.seed_demo_data import (
    DEFAULT_ADMIN_EMAIL,
    DEFAULT_ADMIN_PASSWORD,
    DEFAULT_LEARNER_EMAIL,
    DEMO_LESSONS,
    seed_demo_data,
)

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set"),
]


@pytest_asyncio.fixture
async def session_factory():
    engine = create_async_engine(TEST_DATABASE_URL, poolclass=None)

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)

    yield async_sessionmaker(bind=engine, expire_on_commit=False)

    await engine.dispose()


async def test_seed_creates_admin_learner_and_ready_lessons(session_factory) -> None:
    counts = await seed_demo_data(session_factory)

    assert counts == {"users_created": 2, "lessons_created": len(DEMO_LESSONS)}

    async with session_factory() as session:
        admin = await session.scalar(
            select(UserModel).where(UserModel.email == DEFAULT_ADMIN_EMAIL)
        )
        assert admin is not None
        assert admin.role == "admin"
        assert admin.is_active is True
        # The hash must be a real Argon2 hash the login flow accepts.
        assert Argon2PasswordHasher().verify(
            DEFAULT_ADMIN_PASSWORD, PasswordHash(admin.hashed_password)
        )

        learner = await session.scalar(
            select(UserModel).where(UserModel.email == DEFAULT_LEARNER_EMAIL)
        )
        assert learner is not None
        assert learner.role == "user"

        lessons = (await session.scalars(select(LessonModel))).all()
        assert len(lessons) == len(DEMO_LESSONS)
        assert {lesson.owner_id for lesson in lessons} == {learner.id}
        assert {lesson.status for lesson in lessons} == {"ready"}
        assert any(lesson.visibility == "public" for lesson in lessons)
        assert any(lesson.visibility == "pending_review" for lesson in lessons)

        for lesson in lessons:
            assert lesson.sentences, f"lesson {lesson.title!r} has no sentences"
            assert [s.index for s in lesson.sentences] == list(range(len(lesson.sentences)))
            assert lesson.duration_seconds == lesson.sentences[-1].end_seconds


async def test_seed_is_idempotent(session_factory) -> None:
    await seed_demo_data(session_factory)

    second = await seed_demo_data(session_factory)

    assert second == {"users_created": 0, "lessons_created": 0}

    async with session_factory() as session:
        users = (await session.scalars(select(UserModel))).all()
        lessons = (await session.scalars(select(LessonModel))).all()

    assert len(users) == 2
    assert len(lessons) == len(DEMO_LESSONS)
