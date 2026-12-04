"""Integration test: SubmitMediaJob on real PostgreSQL commits before it queues.

The bug this guards against only exists with a real database: the worker reads
the job in a *different* session. If the command left before the commit, that
session would not see the job, `claim` would return None and the job would
stay PENDING forever. The in-memory fakes have no transactions, so they cannot
show it.

Skipped unless TEST_DATABASE_URL points at a disposable database.
"""

import asyncio
import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from app.application.commands.process_media import ProcessMediaCommand
from app.application.use_cases.submit_media_job import SubmitMediaJob
from app.domain.entities.job import Job
from app.domain.entities.lesson import Lesson
from app.domain.exceptions import QueueUnavailableError
from app.domain.value_objects.job_status import JobStatus
from app.infrastructure.database import models  # noqa: F401  (registers every model)
from app.infrastructure.database.base import Base
from app.infrastructure.database.repositories.sqlalchemy_job_repository import (
    SqlAlchemyJobRepository,
)
from app.infrastructure.database.repositories.sqlalchemy_lesson_repository import (
    SqlAlchemyLessonRepository,
)
from app.infrastructure.database.unit_of_work import SqlAlchemyUnitOfWork
from app.infrastructure.messaging.fake_command_queue import FakeCommandQueue

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set"),
]


@pytest_asyncio.fixture
async def engine():
    engine = create_async_engine(TEST_DATABASE_URL)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


async def a_lesson(engine: AsyncEngine) -> Lesson:
    owner = uuid.uuid4()
    async with engine.begin() as connection:
        await connection.execute(
            text(
                "INSERT INTO users (id, email, hashed_password, is_active) "
                "VALUES (:id, :e, 'x', true)"
            ),
            {"id": owner, "e": f"{owner}@example.com"},
        )
    lesson = Lesson.create(
        owner_id=owner, title="t", source_type="local_file", media_path="a.wav", language="en"
    )
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with factory() as session, session.begin():
        await SqlAlchemyLessonRepository(session).save(lesson)
    return lesson


class WorkerClaimsAtPublish(FakeCommandQueue):
    """Plays a fast worker: the moment the command is published, another session
    (as the worker process would have) tries to claim the job."""

    def __init__(self, engine: AsyncEngine) -> None:
        super().__init__()
        self._factory = async_sessionmaker(bind=engine, expire_on_commit=False)
        self.claimed: Job | None = None

    async def publish(self, command: ProcessMediaCommand) -> None:
        await super().publish(command)
        async with self._factory() as worker_session, worker_session.begin():
            self.claimed = await SqlAlchemyJobRepository(worker_session).claim(
                command.job_id, command.attempt
            )


async def test_a_worker_that_takes_the_command_at_once_finds_the_job(engine: AsyncEngine) -> None:
    lesson = await a_lesson(engine)
    queue = WorkerClaimsAtPublish(engine)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)

    async with factory() as session:  # the API request's session
        submit = SubmitMediaJob(
            SqlAlchemyLessonRepository(session),
            SqlAlchemyJobRepository(session),
            queue,
            SqlAlchemyUnitOfWork(session),
        )
        job = await submit.execute(lesson.id, requested_by=lesson.owner_id)

    assert queue.claimed is not None and queue.claimed.id == job.id
    assert queue.claimed.status is JobStatus.DOWNLOADING


async def test_a_queue_failure_leaves_a_committed_failed_job(engine: AsyncEngine) -> None:
    lesson = await a_lesson(engine)
    queue = FakeCommandQueue()
    queue.go_down()
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)

    async with factory() as session:
        submit = SubmitMediaJob(
            SqlAlchemyLessonRepository(session),
            SqlAlchemyJobRepository(session),
            queue,
            SqlAlchemyUnitOfWork(session),
        )
        with pytest.raises(QueueUnavailableError):
            await submit.execute(lesson.id, requested_by=lesson.owner_id)

    async with factory() as other:  # a fresh session sees only committed data
        (job,) = await SqlAlchemyJobRepository(other).find_by_owner(lesson.owner_id)
    assert job.status is JobStatus.FAILED


class DeletesTheLessonMidCompensation(SqlAlchemyJobRepository):
    """Fixed interleaving for the lock-order race: right after fail_pending() has
    locked the job row, another request (session B) deletes the lesson. That DELETE
    locks the lesson, then needs the job row for CASCADE."""

    def __init__(self, session, engine: AsyncEngine, lesson_id: uuid.UUID) -> None:  # type: ignore[no-untyped-def]
        super().__init__(session)
        self._factory = async_sessionmaker(bind=engine)
        self._lesson_id = lesson_id
        self.deleter: asyncio.Task | None = None

    async def fail_pending(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        result = await super().fail_pending(*args, **kwargs)
        self.deleter = asyncio.create_task(self._delete_lesson())
        await asyncio.sleep(0.3)  # let B take the lesson lock and queue on the job lock
        return result

    async def _delete_lesson(self) -> None:
        async with self._factory() as session, session.begin():
            await session.execute(
                text("DELETE FROM lessons WHERE id = :id"), {"id": self._lesson_id}
            )


async def test_deleting_the_lesson_during_the_queue_failure_does_not_deadlock(
    engine: AsyncEngine,
) -> None:
    # Locks must be taken in one order, Lesson -> Job, like the CASCADE of a lesson
    # delete. Job -> Lesson here made PostgreSQL abort one side with "deadlock detected".
    lesson = await a_lesson(engine)
    queue = FakeCommandQueue()
    queue.go_down()

    async with async_sessionmaker(bind=engine, expire_on_commit=False)() as session:
        jobs = DeletesTheLessonMidCompensation(session, engine, lesson.id)
        submit = SubmitMediaJob(
            SqlAlchemyLessonRepository(session), jobs, queue, SqlAlchemyUnitOfWork(session)
        )
        with pytest.raises(QueueUnavailableError):  # the original error, not a deadlock
            await submit.execute(lesson.id, requested_by=lesson.owner_id)
    assert jobs.deleter is not None
    await asyncio.wait_for(jobs.deleter, timeout=5)  # the user's delete went through too

    async with engine.connect() as connection:
        assert await connection.scalar(text("SELECT count(*) FROM lessons")) == 0
        assert await connection.scalar(text("SELECT count(*) FROM jobs")) == 0


class DeletesTheLessonAfterTheFirstRead(SqlAlchemyLessonRepository):
    """Fixed interleaving for the read-then-insert race: right after the use case
    first reads the lesson, another request (session B) deletes it."""

    def __init__(self, session, engine: AsyncEngine) -> None:  # type: ignore[no-untyped-def]
        super().__init__(session)
        self._factory = async_sessionmaker(bind=engine)
        self.deleter: asyncio.Task | None = None

    async def _then_delete(self, lesson):  # type: ignore[no-untyped-def]
        if self.deleter is None and lesson is not None:
            self.deleter = asyncio.create_task(self._delete(lesson.id))
            await asyncio.sleep(0.3)  # without a row lock, B's delete commits here
        return lesson

    async def find_by_id(self, entity_id):  # type: ignore[no-untyped-def]
        return await self._then_delete(await super().find_by_id(entity_id))

    async def lock(self, lesson_id):  # type: ignore[no-untyped-def]
        return await self._then_delete(await super().lock(lesson_id))

    async def _delete(self, lesson_id: uuid.UUID) -> None:
        async with self._factory() as session, session.begin():
            await session.execute(text("DELETE FROM lessons WHERE id = :id"), {"id": lesson_id})


async def test_deleting_the_lesson_while_submitting_is_not_a_server_error(
    engine: AsyncEngine,
) -> None:
    # Reading without a lock let the delete commit before the job insert, which then
    # broke the foreign key (IntegrityError -> 500). Locking the lesson on the first
    # read makes the delete wait for our commit; its CASCADE then removes the job.
    lesson = await a_lesson(engine)

    async with async_sessionmaker(bind=engine, expire_on_commit=False)() as session:
        lessons = DeletesTheLessonAfterTheFirstRead(session, engine)
        submit = SubmitMediaJob(
            lessons,
            SqlAlchemyJobRepository(session),
            FakeCommandQueue(),
            SqlAlchemyUnitOfWork(session),
        )
        await submit.execute(lesson.id, requested_by=lesson.owner_id)
    assert lessons.deleter is not None
    await asyncio.wait_for(lessons.deleter, timeout=5)

    async with engine.connect() as connection:
        assert await connection.scalar(text("SELECT count(*) FROM lessons")) == 0
        assert await connection.scalar(text("SELECT count(*) FROM jobs")) == 0
