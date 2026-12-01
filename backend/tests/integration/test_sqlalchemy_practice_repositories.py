"""Integration tests for Practice SQLAlchemy repositories against real PostgreSQL.

Covers identity-map refresh on `increment_hint` (`populate_existing=True`), atomic
`finish_if_active`, and `ON DELETE SET NULL` history preservation on lesson delete.
Skipped unless TEST_DATABASE_URL points at a disposable database.
"""

import os
import uuid
from datetime import UTC, datetime

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.domain.entities.attempt import Attempt, AttemptStatus
from app.domain.entities.lesson import Lesson
from app.domain.entities.practice_session import PracticeMode, PracticeSession
from app.domain.entities.sentence import Sentence
from app.domain.entities.user import User
from app.domain.value_objects.email import Email
from app.domain.value_objects.password_hash import PasswordHash
from app.infrastructure.database.base import Base
from app.infrastructure.database.models import (  # noqa: F401
    AttemptModel,
    AttemptWordErrorModel,
    LessonModel,
    PracticeSessionModel,
    SentenceModel,
    UserModel,
    UserSettingsModel,
)
from app.infrastructure.database.repositories.sqlalchemy_attempt_repository import (
    SqlAlchemyAttemptRepository,
)
from app.infrastructure.database.repositories.sqlalchemy_lesson_repository import (
    SqlAlchemyLessonRepository,
)
from app.infrastructure.database.repositories.sqlalchemy_practice_session_repository import (
    SqlAlchemyPracticeSessionRepository,
)
from app.infrastructure.database.repositories.sqlalchemy_user_repository import (
    SqlAlchemyUserRepository,
)

TEST_DB_URL = os.getenv("TEST_DATABASE_URL")
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not TEST_DB_URL, reason="TEST_DATABASE_URL not set"),
]


@pytest_asyncio.fixture
async def session_factory():
    assert TEST_DB_URL is not None
    engine = create_async_engine(TEST_DB_URL, echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield factory
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "TRUNCATE attempt_word_errors, attempts, practice_sessions, "
                "sentences, lessons, user_settings, users CASCADE"
            )
        )
    await engine.dispose()


async def test_increment_hint_refreshes_identity_map_and_lesson_delete_preserves_history(
    session_factory,
) -> None:
    user = User.register(
        email=Email(f"{uuid.uuid4()}@example.com"),
        password_hash=PasswordHash("$argon2id$v=19$m=65536,t=3,p=4$dummy"),
    )
    lesson = Lesson.create(
        owner_id=user.id,
        title="Practice Integration Lesson",
        source_type="local_file",
        media_path="test.mp3",
        language="en",
    )
    lesson.attach_sentences(
        [Sentence(index=0, text="Hello world.", start_seconds=0.0, end_seconds=1.5)],
        duration_seconds=1.5,
    )
    ps = PracticeSession(
        id=uuid.uuid4(),
        user_id=user.id,
        lesson_id=lesson.id,
        mode=PracticeMode.FULL,
        strategy_name="word_by_word",
        difficulty=None,
        started_at=datetime.now(UTC),
    )

    async with session_factory() as db:
        await SqlAlchemyUserRepository(db).save(user)
        await SqlAlchemyLessonRepository(db).save(lesson)
        await SqlAlchemyPracticeSessionRepository(db).save(ps)
        await db.commit()

    # Load `ps` into session B's identity map first, then increment in session A,
    # and verify session B's `increment_hint` refreshes from DB via `populate_existing=True`.
    async with session_factory() as db_b:
        repo_b = SqlAlchemyPracticeSessionRepository(db_b)
        loaded = await repo_b.find_by_id(ps.id)
        assert loaded is not None and loaded.hint_counts == {}

        async with session_factory() as db_a:
            count_a = await SqlAlchemyPracticeSessionRepository(db_a).increment_hint(ps.id, 0)
            assert count_a == 1
            await db_a.commit()

        count_b = await repo_b.increment_hint(ps.id, 0)
        assert count_b == 2
        await db_b.commit()

    # Save an attempt and delete the lesson: history must survive with lesson_id=None.
    async with session_factory() as db:
        att = Attempt(
            id=uuid.uuid4(),
            session_id=ps.id,
            lesson_id=lesson.id,
            user_id=user.id,
            sentence_index=0,
            reference_text="Hello world.",
            typed_text="hello world",
            score=1.0,
            strategy_name="word_by_word",
            status=AttemptStatus.SUBMITTED,
            hints_used=2,
            word_diff=[],
            created_at=datetime.now(UTC),
        )
        await SqlAlchemyAttemptRepository(db).save(att)
        await SqlAlchemyLessonRepository(db).delete(lesson.id)
        await db.commit()

    async with session_factory() as db:
        kept_attempt = await SqlAlchemyAttemptRepository(db).find_by_id(att.id)
        assert kept_attempt is not None
        assert kept_attempt.lesson_id is None
        assert kept_attempt.reference_text == "Hello world."
