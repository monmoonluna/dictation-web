"""Integration test: the demo seed script against a real PostgreSQL (task 9.4).

Skipped unless TEST_DATABASE_URL points at a disposable database.
"""

import asyncio
import os
import wave
from collections.abc import Iterator

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

import app.infrastructure.database.session as database_session
from app.domain.services.media_source_guard import validate_owned_media_path
from app.domain.value_objects.password_hash import PasswordHash
from app.infrastructure.database.base import Base
from app.infrastructure.database.models import LessonModel, UserModel
from app.infrastructure.security.password_hasher import Argon2PasswordHasher
from app.infrastructure.storage.local_media_storage import LocalMediaStorage
from app.main import create_app
from scripts.seed_demo_data import (
    DEFAULT_ADMIN_EMAIL,
    DEFAULT_ADMIN_PASSWORD,
    DEFAULT_LEARNER_EMAIL,
    DEFAULT_LEARNER_PASSWORD,
    DEMO_LESSONS,
    seed_demo_data,
)

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set"),
]


async def _reset_schema(engine) -> None:
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)


@pytest_asyncio.fixture
async def session_factory():
    engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)

    await _reset_schema(engine)

    yield async_sessionmaker(bind=engine, expire_on_commit=False)

    await engine.dispose()


@pytest.fixture
def demo_storage(tmp_path) -> LocalMediaStorage:
    """Real storage under a temp root: the seed writes each lesson's audio
    there, and without it the seed warns that the lessons have no audio."""
    return LocalMediaStorage(tmp_path)


@pytest.fixture
def seeded_api_client(monkeypatch: pytest.MonkeyPatch, tmp_path) -> Iterator[TestClient]:
    """A live app on a freshly seeded database, so login goes through HTTP."""
    engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)
    asyncio.run(_reset_schema(engine))

    factory = async_sessionmaker(engine, expire_on_commit=False)
    asyncio.run(seed_demo_data(factory, media_storage=LocalMediaStorage(tmp_path)))
    monkeypatch.setattr(database_session, "get_session_factory", lambda: factory)

    try:
        with TestClient(create_app()) as client:
            yield client
    finally:
        asyncio.run(engine.dispose())


async def test_seed_creates_admin_learner_and_ready_lessons(session_factory, demo_storage) -> None:
    result = await seed_demo_data(session_factory, media_storage=demo_storage)

    assert result.users_created == 2
    assert result.lessons_created == len(DEMO_LESSONS)
    assert result.warnings == ()
    assert {(account.email, account.role) for account in result.accounts} == {
        (DEFAULT_ADMIN_EMAIL, "admin"),
        (DEFAULT_LEARNER_EMAIL, "user"),
    }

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


async def test_every_seeded_lesson_has_audio_the_route_can_serve(
    session_factory, demo_storage, tmp_path
) -> None:
    """Rows alone are not enough.

    A seeded lesson is `ready` and `local_file`, so the API advertises an
    `audio_url` for it; when the file is missing the player silently falls back
    to reading the sentence aloud. So the row's `media_path` must be under the
    owner's folder (the guard rejects anything else with 400) and a real file
    must be sitting at it.
    """
    result = await seed_demo_data(session_factory, media_storage=demo_storage)

    assert result.audio_files_written == len(DEMO_LESSONS)
    assert result.warnings == ()

    async with session_factory() as session:
        lessons = (await session.scalars(select(LessonModel))).all()

    for lesson in lessons:
        assert lesson.media_path.startswith(f"{lesson.owner_id}/"), lesson.media_path
        # The same guard the media route applies before opening the file.
        assert validate_owned_media_path(lesson.owner_id, lesson.media_path)

        stored = tmp_path / lesson.media_path
        assert stored.is_file(), f"no audio at {lesson.media_path}"
        with wave.open(str(stored)) as audio:
            seconds = audio.getnframes() / audio.getframerate()
        assert seconds == pytest.approx(lesson.duration_seconds, abs=0.01)


async def test_seeding_without_storage_says_so_instead_of_passing_quietly(
    session_factory,
) -> None:
    """The failure mode is inaudible on screen, so it must be loud in the log."""
    result = await seed_demo_data(session_factory)

    assert result.audio_files_written == 0
    assert any("no media storage" in warning for warning in result.warnings)


async def test_seed_is_idempotent(session_factory, demo_storage) -> None:
    await seed_demo_data(session_factory, media_storage=demo_storage)

    second = await seed_demo_data(session_factory, media_storage=demo_storage)

    assert second.users_created == 0
    assert second.lessons_created == 0
    # Re-running over the seed's own rows is the normal case and must stay
    # quiet: a warning here reads as "the seed failed".
    assert second.warnings == ()

    async with session_factory() as session:
        users = (await session.scalars(select(UserModel))).all()
        lessons = (await session.scalars(select(LessonModel))).all()

    assert len(users) == 2
    assert len(lessons) == len(DEMO_LESSONS)


async def test_seed_reports_an_existing_user_whose_role_differs(
    session_factory, demo_storage
) -> None:
    """Users are matched by email only, so say when the role is not ours."""
    async with session_factory() as session:
        session.add(
            UserModel(
                email=DEFAULT_ADMIN_EMAIL,
                hashed_password=Argon2PasswordHasher().hash("Whatever123!").value,
                full_name="Pre-existing",
                is_active=True,
                role="user",
            )
        )
        await session.commit()

    result = await seed_demo_data(session_factory, media_storage=demo_storage)

    assert result.users_created == 1
    admin = next(a for a in result.accounts if a.email == DEFAULT_ADMIN_EMAIL)
    assert admin.role == "user"
    assert admin.created is False
    assert any("already exists with role 'user'" in warning for warning in result.warnings)


async def test_seed_warns_when_an_existing_user_is_deactivated(
    session_factory, demo_storage
) -> None:
    """Login fails for a deactivated user, so do not leave that unsaid."""
    async with session_factory() as session:
        session.add(
            UserModel(
                email=DEFAULT_ADMIN_EMAIL,
                hashed_password=Argon2PasswordHasher().hash(DEFAULT_ADMIN_PASSWORD).value,
                full_name="Deactivated",
                is_active=False,
                role="admin",
            )
        )
        await session.commit()

    result = await seed_demo_data(session_factory, media_storage=demo_storage)

    assert result.users_created == 1
    assert any("deactivated" in warning for warning in result.warnings)
    # The role and password are both fine here, so nothing else is worth saying.
    assert len(result.warnings) == 1


async def test_seed_survives_a_user_left_by_seed_dev_user(session_factory, demo_storage) -> None:
    """Review of PR #80 found this crashing with `InvalidPasswordHashError`.

    `seed_dev_user.py` writes the literal string "dev-placeholder-not-for-login"
    into `hashed_password`. Comparing the demo password against it built a
    `PasswordHash`, which rejects anything without a modular-crypt prefix, so
    the seed died on a traceback instead of reporting the row.
    """
    async with session_factory() as session:
        session.add(
            UserModel(
                email=DEFAULT_LEARNER_EMAIL,
                hashed_password="dev-placeholder-not-for-login",
                full_name="Left by seed_dev_user",
                is_active=True,
                role="user",
            )
        )
        await session.commit()

    result = await seed_demo_data(session_factory, media_storage=demo_storage)

    # The admin is still created and the lessons still land on the existing row.
    assert result.users_created == 1
    assert result.lessons_created == len(DEMO_LESSONS)
    assert any("cannot verify" in warning for warning in result.warnings)

    async with session_factory() as session:
        lessons = (await session.scalars(select(LessonModel))).all()
        learner = await session.scalar(
            select(UserModel).where(UserModel.email == DEFAULT_LEARNER_EMAIL)
        )
    assert learner is not None
    assert {lesson.owner_id for lesson in lessons} == {learner.id}


async def test_seed_warns_when_an_existing_password_differs(session_factory, demo_storage) -> None:
    """The seed never resets a password, so the documented one may not work."""
    async with session_factory() as session:
        session.add(
            UserModel(
                email=DEFAULT_ADMIN_EMAIL,
                hashed_password=Argon2PasswordHasher().hash("SomethingElse123!").value,
                full_name="Own password",
                is_active=True,
                role="admin",
            )
        )
        await session.commit()

    result = await seed_demo_data(session_factory, media_storage=demo_storage)

    assert any("different password" in warning for warning in result.warnings)


@pytest.mark.parametrize(
    ("email", "password", "expected_role"),
    [
        pytest.param(DEFAULT_ADMIN_EMAIL, DEFAULT_ADMIN_PASSWORD, "admin", id="admin"),
        pytest.param(DEFAULT_LEARNER_EMAIL, DEFAULT_LEARNER_PASSWORD, "user", id="learner"),
    ],
)
def test_seeded_accounts_can_log_in_through_the_api(
    seeded_api_client: TestClient, email: str, password: str, expected_role: str
) -> None:
    """The review found a 422 here: the defaults must clear `EmailStr` too."""
    logged_in = seeded_api_client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}
    )
    assert logged_in.status_code == 200, logged_in.text

    profile = seeded_api_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {logged_in.json()['access_token']}"},
    )
    assert profile.status_code == 200, profile.text
    assert profile.json()["email"] == email
    assert profile.json()["role"] == expected_role


def test_seeded_learner_sees_every_demo_lesson(seeded_api_client: TestClient) -> None:
    logged_in = seeded_api_client.post(
        "/api/v1/auth/login",
        json={"email": DEFAULT_LEARNER_EMAIL, "password": DEFAULT_LEARNER_PASSWORD},
    )
    assert logged_in.status_code == 200, logged_in.text

    listed = seeded_api_client.get(
        "/api/v1/lessons",
        headers={"Authorization": f"Bearer {logged_in.json()['access_token']}"},
    )
    assert listed.status_code == 200, listed.text
    assert listed.json()["total"] == len(DEMO_LESSONS)
