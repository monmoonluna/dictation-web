"""Integration test: the lessons/sentences mapping against a real PostgreSQL.

Week 4 showed that an in-memory repository cannot find mapping bugs
(`MissingGreenlet` on an `onupdate` column). The sentence relationship is
exactly the kind of mapping that only breaks against a real session, so it is
tested here rather than only in memory.

Skipped unless TEST_DATABASE_URL points at a disposable database.
"""

import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.domain.entities.lesson import Lesson
from app.domain.entities.sentence import Sentence
from app.domain.entities.user import User
from app.domain.value_objects.email import Email
from app.domain.value_objects.lesson_status import LessonStatus
from app.infrastructure.database.base import Base
from app.infrastructure.database.models import (  # noqa: F401
    LessonModel,
    SentenceModel,
    UserModel,
    UserSettingsModel,
)
from app.infrastructure.database.repositories.sqlalchemy_lesson_repository import (
    SqlAlchemyLessonRepository,
)
from app.infrastructure.database.repositories.sqlalchemy_user_repository import (
    SqlAlchemyUserRepository,
)
from app.infrastructure.security.password_hasher import Argon2PasswordHasher

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set"),
]


@pytest_asyncio.fixture
async def session():
    engine = create_async_engine(TEST_DATABASE_URL, poolclass=None)

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with factory() as open_session:
        yield open_session

    await engine.dispose()


@pytest_asyncio.fixture
async def owner_id(session) -> uuid.UUID:
    """Lessons have a real foreign key, so the owner must exist."""
    user = await SqlAlchemyUserRepository(session).save(
        User.register(
            email=Email("owner@example.com"),
            password_hash=Argon2PasswordHasher().hash("password123"),
            full_name="Owner",
        )
    )
    return user.id


def a_lesson(owner_id: uuid.UUID) -> Lesson:
    return Lesson.create(
        owner_id=owner_id,
        title="Weather report",
        source_type="local_file",
        media_path="storage/media/abc.wav",
        language="en",
    )


def sentences(count: int = 3) -> list[Sentence]:
    return [
        Sentence(index=i, text=f"line {i}", start_seconds=i * 2.0, end_seconds=i * 2.0 + 2.0)
        for i in range(count)
    ]


async def test_save_then_find_round_trips_every_field(session, owner_id) -> None:
    repository = SqlAlchemyLessonRepository(session)
    lesson = a_lesson(owner_id)
    lesson.attach_sentences(sentences(), duration_seconds=6.0)

    saved = await repository.save(lesson)
    found = await repository.find_by_id(saved.id)

    assert found is not None
    assert found.title == "Weather report"
    assert found.status is LessonStatus.READY
    assert found.duration_seconds == 6.0
    assert [s.text for s in found.sentences] == ["line 0", "line 1", "line 2"]


async def test_sentences_come_back_in_index_order(session, owner_id) -> None:
    repository = SqlAlchemyLessonRepository(session)
    lesson = a_lesson(owner_id)
    lesson.attach_sentences(list(reversed(sentences())), duration_seconds=6.0)
    saved = await repository.save(lesson)

    found = await repository.find_by_id(saved.id)

    assert [s.index for s in found.sentences] == [0, 1, 2]


async def test_reading_a_lesson_does_not_trigger_a_lazy_load(session, owner_id) -> None:
    """The regression guard for week 4's MissingGreenlet: `selectin` must load
    the sentences eagerly, inside the async context."""
    repository = SqlAlchemyLessonRepository(session)
    lesson = a_lesson(owner_id)
    lesson.attach_sentences(sentences(2), duration_seconds=4.0)
    saved = await repository.save(lesson)

    session.expire_all()
    found = await repository.find_by_id(saved.id)

    assert len(found.sentences) == 2


async def test_update_persists_the_status_as_a_value_object(session, owner_id) -> None:
    repository = SqlAlchemyLessonRepository(session)
    saved = await repository.save(a_lesson(owner_id))

    updated = await repository.update(saved.id, {"status": LessonStatus.PROCESSING})

    assert updated.status is LessonStatus.PROCESSING
    assert (await repository.find_by_id(saved.id)).status is LessonStatus.PROCESSING


async def test_update_rejects_an_unknown_field(session, owner_id) -> None:
    """A DB column name must never reach the repository from above."""
    repository = SqlAlchemyLessonRepository(session)
    saved = await repository.save(a_lesson(owner_id))

    with pytest.raises(KeyError):
        await repository.update(saved.id, {"owner_id": uuid.uuid4()})


async def test_replacing_the_transcript_removes_the_old_rows(session, owner_id) -> None:
    """Without delete-orphan a re-transcription would leave stale sentences."""
    repository = SqlAlchemyLessonRepository(session)
    lesson = a_lesson(owner_id)
    lesson.attach_sentences(sentences(3), duration_seconds=6.0)
    saved = await repository.save(lesson)

    await repository.replace_sentences(saved.id, sentences(1))

    remaining = await session.execute(text("SELECT count(*) FROM sentences"))
    assert remaining.scalar() == 1


async def test_find_by_owner_only_returns_that_owner(session, owner_id) -> None:
    repository = SqlAlchemyLessonRepository(session)
    other = await SqlAlchemyUserRepository(session).save(
        User.register(
            email=Email("other@example.com"),
            password_hash=Argon2PasswordHasher().hash("password123"),
            full_name="Other",
        )
    )
    await repository.save(a_lesson(owner_id))
    await repository.save(a_lesson(other.id))

    assert len(await repository.find_by_owner(owner_id)) == 1


async def test_deleting_a_lesson_deletes_its_sentences(session, owner_id) -> None:
    repository = SqlAlchemyLessonRepository(session)
    lesson = a_lesson(owner_id)
    lesson.attach_sentences(sentences(2), duration_seconds=4.0)
    saved = await repository.save(lesson)

    await repository.delete(saved.id)
    await repository.delete(saved.id)

    remaining = await session.execute(text("SELECT count(*) FROM sentences"))
    assert remaining.scalar() == 0


async def test_deleting_the_owner_deletes_the_lesson(session, owner_id) -> None:
    """The FK is ON DELETE CASCADE, so no lesson is left orphaned."""
    repository = SqlAlchemyLessonRepository(session)
    await repository.save(a_lesson(owner_id))

    await session.execute(text("DELETE FROM users WHERE id = :id"), {"id": owner_id})

    remaining = await session.execute(text("SELECT count(*) FROM lessons"))
    assert remaining.scalar() == 0


async def test_saving_the_same_id_twice_raises(session, owner_id) -> None:
    """The SQL half of the `save()` contract.

    `InMemoryLessonRepository` refuses this with ValueError; here SQLAlchemy
    refuses it with IntegrityError. Different exception, same rule: save()
    inserts, it never updates.
    """
    repository = SqlAlchemyLessonRepository(session)
    saved = await repository.save(a_lesson(owner_id))

    clash = a_lesson(owner_id)
    clash.id = saved.id

    with pytest.raises(IntegrityError):
        await repository.save(clash)


# --- added by C (wave 2) for the lock order Lesson -> Job: see PART_C_DESIGN.md ----


async def test_lock_returns_none_for_a_missing_lesson(session) -> None:  # type: ignore[no-untyped-def]
    assert await SqlAlchemyLessonRepository(session).lock(uuid.uuid4()) is None


async def test_lock_blocks_a_concurrent_delete_until_the_transaction_ends(
    session, owner_id
) -> None:  # type: ignore[no-untyped-def]
    import asyncio

    lessons = SqlAlchemyLessonRepository(session)
    lesson = await lessons.save(a_lesson(owner_id))
    await session.commit()
    factory = async_sessionmaker(bind=session.bind, expire_on_commit=False)

    async def delete_elsewhere() -> None:
        async with factory() as other, other.begin():
            await other.execute(text("DELETE FROM lessons WHERE id = :id"), {"id": lesson.id})

    locked = await lessons.lock(lesson.id)
    deleter = asyncio.create_task(delete_elsewhere())
    await asyncio.sleep(0.3)
    assert locked is not None and not deleter.done()  # the delete waits for our lock
    await session.commit()
    await asyncio.wait_for(deleter, timeout=5)
