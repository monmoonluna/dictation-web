"""Retry and cancel on real PostgreSQL. Every race has a fixed order: one side holds its
row lock, the test waits until the other side is really blocked (pg_stat_activity),
then lets the first side commit."""

import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from app.application.use_cases.cancel_media_job import CancelMediaJob
from app.application.use_cases.job_messages import CANCELLED_MESSAGE
from app.application.use_cases.retry_media_job import RetryMediaJob
from app.application.use_cases.submit_media_job import SubmitMediaJob
from app.application.use_cases.sweep_jobs import SweepJobs
from app.domain.entities.job import Job
from app.domain.entities.lesson import Lesson
from app.domain.exceptions import InvalidJobTransitionError, JobAlreadyRunningError
from app.domain.value_objects.job_error_kind import JobErrorKind
from app.domain.value_objects.job_status import JobStatus
from app.domain.value_objects.lesson_status import LessonStatus
from app.infrastructure.database import models  # noqa: F401  (registers every model)
from app.infrastructure.database.base import Base
from app.infrastructure.database.job_transactions import SqlAlchemyJobTransactions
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


class World:
    def __init__(self, engine: AsyncEngine, lesson: Lesson, job: Job) -> None:
        self.engine, self.lesson, self.job = engine, lesson, job
        self.owner = lesson.owner_id
        self.sessions = async_sessionmaker(bind=engine, expire_on_commit=False)
        self.queue = FakeCommandQueue()

    @classmethod
    async def create(cls, engine: AsyncEngine, status: JobStatus) -> "World":
        owner = uuid.uuid4()
        async with engine.begin() as connection:
            await connection.execute(
                text(
                    "INSERT INTO users (id, email, hashed_password, is_active) "
                    "VALUES (:id, :e, 'x', true)"
                ),
                {"id": owner, "e": f"{owner}@example.com"},
            )
        lesson = Lesson.create(owner, "t", "local_file", "a.wav", "en")
        lesson.mark_processing()
        job = Job.create(lesson.id, owner)
        if status is JobStatus.FAILED:
            job.fail("network", JobErrorKind.TRANSIENT)
            lesson.mark_failed("network")
        elif status is JobStatus.SEGMENTING:
            job.start()
            job.advance(JobStatus.SEGMENTING)
        world = cls(engine, lesson, job)
        async with world.sessions() as session, session.begin():
            await SqlAlchemyLessonRepository(session).save(lesson)
            await SqlAlchemyJobRepository(session).save(job)
        return world

    def parts(self, session):  # type: ignore[no-untyped-def]
        return (
            SqlAlchemyLessonRepository(session),
            SqlAlchemyJobRepository(session),
            SqlAlchemyUnitOfWork(session),
        )

    async def retry(self) -> Job:
        async with self.sessions() as session:
            lessons, jobs, uow = self.parts(session)
            return await RetryMediaJob(lessons, jobs, self.queue, uow).execute(
                self.job.id, self.owner
            )

    async def submit(self) -> Job:
        async with self.sessions() as session:
            lessons, jobs, uow = self.parts(session)
            return await SubmitMediaJob(lessons, jobs, self.queue, uow).execute(
                self.lesson.id, self.owner
            )

    async def cancel(self) -> Job:
        async with self.sessions() as session:
            lessons, jobs, uow = self.parts(session)
            return await CancelMediaJob(lessons, jobs, uow).execute(self.job.id, self.owner)

    async def stored(self) -> tuple[Job, Lesson]:
        async with self.sessions() as session:
            lessons, jobs, _ = self.parts(session)
            return await jobs.find_by_id(self.job.id), await lessons.find_by_id(self.lesson.id)

    async def until_someone_waits_for_a_lock(self) -> None:
        for _ in range(200):
            async with self.engine.connect() as connection:
                waiting = await connection.scalar(
                    text(
                        "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock' "
                        "AND datname = current_database()"
                    )
                )
            if waiting:
                return
            await asyncio.sleep(0.02)
        raise AssertionError("nobody is waiting for a lock: the test is not a race")


async def test_retry_is_committed_with_the_lesson(engine: AsyncEngine) -> None:
    world = await World.create(engine, JobStatus.FAILED)
    await world.retry()
    job, lesson = await world.stored()
    assert (job.status, job.attempt) == (JobStatus.PENDING, 2)
    assert lesson.status is LessonStatus.PROCESSING


@pytest.mark.parametrize("other", ["retry", "submit"])
async def test_a_retry_that_waited_for_another_request_is_refused(
    engine: AsyncEngine, other: str
) -> None:
    world = await World.create(engine, JobStatus.FAILED)
    async with world.sessions() as holder:
        lessons, jobs, uow = world.parts(holder)
        lesson = await lessons.lock(world.lesson.id)
        waiting = asyncio.create_task(world.retry())
        await world.until_someone_waits_for_a_lock()
        # The first request, done by hand inside the lock it holds.
        if other == "retry":
            await jobs.retry(world.job.id)
        else:
            await jobs.save(Job.create(lesson.id, world.owner))
        lesson.mark_processing()
        await lessons.update(lesson.id, {"status": lesson.status, "error_message": None})
        await uow.commit()
    with pytest.raises(JobAlreadyRunningError):
        await asyncio.wait_for(waiting, 5)
    assert world.queue.published == []


async def test_the_index_refusal_leaves_the_transaction_usable(engine: AsyncEngine) -> None:
    world = await World.create(engine, JobStatus.FAILED)
    async with world.sessions() as session, session.begin():
        jobs = SqlAlchemyJobRepository(session)
        newer = await jobs.save(Job.create(world.lesson.id, world.owner))
        with pytest.raises(JobAlreadyRunningError):
            await jobs.retry(world.job.id)
        assert await jobs.find_by_id(newer.id) is not None
    job, _ = await world.stored()
    assert (job.status, job.attempt) == (JobStatus.FAILED, 1)


async def test_a_cancel_that_waits_for_the_claim_becomes_a_request(engine: AsyncEngine) -> None:
    world = await World.create(engine, JobStatus.PENDING)
    async with world.sessions() as worker:
        _, jobs, uow = world.parts(worker)
        await jobs.claim(world.job.id, 1)
        waiting = asyncio.create_task(world.cancel())
        await world.until_someone_waits_for_a_lock()
        await uow.commit()
    result = await asyncio.wait_for(waiting, 5)
    _, lesson = await world.stored()
    assert (result.status, result.cancel_requested) == (JobStatus.DOWNLOADING, True)
    assert lesson.status is LessonStatus.PROCESSING


async def test_a_claim_that_waits_for_the_cancel_gets_nothing(engine: AsyncEngine) -> None:
    world = await World.create(engine, JobStatus.PENDING)

    async def claim() -> Job | None:
        async with world.sessions() as session, session.begin():
            return await SqlAlchemyJobRepository(session).claim(world.job.id, 1)

    async with world.sessions() as session:
        lessons, jobs, uow = world.parts(session)
        lesson = await lessons.lock(world.lesson.id)
        await jobs.cancel(world.job.id)
        waiting = asyncio.create_task(claim())
        await world.until_someone_waits_for_a_lock()
        lesson.mark_failed(CANCELLED_MESSAGE)
        await uow.commit()
    assert await asyncio.wait_for(waiting, 5) is None


async def test_a_cancel_committed_before_the_save_wins(engine: AsyncEngine) -> None:
    world = await World.create(engine, JobStatus.SEGMENTING)

    async def complete() -> Job | None:
        async with world.sessions() as session, session.begin():
            return await SqlAlchemyJobRepository(session).complete(world.job.id, 1)

    async with world.sessions() as session:
        _, jobs, uow = world.parts(session)
        await jobs.cancel(world.job.id)
        waiting = asyncio.create_task(complete())
        await world.until_someone_waits_for_a_lock()
        await uow.commit()
    result = await asyncio.wait_for(waiting, 5)
    assert result is not None and result.status is JobStatus.CANCELLED


async def test_cancelling_a_waiting_job_lets_the_lesson_be_submitted_again(
    engine: AsyncEngine,
) -> None:
    world = await World.create(engine, JobStatus.PENDING)
    await world.cancel()
    job, lesson = await world.stored()
    assert job.status is JobStatus.CANCELLED
    assert (lesson.status, lesson.error_message) == (LessonStatus.FAILED, CANCELLED_MESSAGE)
    assert (await world.submit()).id != world.job.id


async def test_find_stale_pages_through_matching_rows_only(engine: AsyncEngine) -> None:
    worlds = [await World.create(engine, JobStatus.PENDING) for _ in range(3)]
    await World.create(engine, JobStatus.FAILED)
    later = datetime.now(UTC) + timedelta(minutes=1)
    async with async_sessionmaker(bind=engine)() as session:
        jobs = SqlAlchemyJobRepository(session)
        first = await jobs.find_stale({JobStatus.PENDING}, later, 2, None)
        rest = await jobs.find_stale({JobStatus.PENDING}, later, 2, first[-1].job_id)
        none = await jobs.find_stale({JobStatus.PENDING}, later - timedelta(hours=1), 2, None)
    found = [stale.job_id for stale in first + rest]
    assert found == sorted(world.job.id for world in worlds)
    assert first[0].attempt == 1 and first[0].status is JobStatus.PENDING
    assert none == []


async def test_a_worker_back_from_the_dead_cannot_write_over_the_retry(
    engine: AsyncEngine,
) -> None:
    # `attempt` is the fencing token: no lease column is needed for this.
    world = await World.create(engine, JobStatus.SEGMENTING)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    sweep = SweepJobs(
        SqlAlchemyJobTransactions(factory),
        world.queue,
        now=lambda: datetime.now(UTC) + timedelta(hours=2),
    )
    await sweep.execute()
    assert (await world.retry()).attempt == 2
    async with factory() as late, late.begin():
        assert await SqlAlchemyJobRepository(late).complete(world.job.id, 1) is None
    job, lesson = await world.stored()
    assert (job.status, job.attempt) == (JobStatus.PENDING, 2)
    assert lesson.status is LessonStatus.PROCESSING


async def test_an_older_job_of_the_lesson_cannot_be_retried(engine: AsyncEngine) -> None:
    world = await World.create(engine, JobStatus.FAILED)
    newer = Job.create(world.lesson.id, world.owner)
    newer.created_at = world.job.created_at + timedelta(seconds=1)
    newer.fail("network", JobErrorKind.TRANSIENT)
    async with world.sessions() as session, session.begin():
        await SqlAlchemyJobRepository(session).save(newer)
    with pytest.raises(InvalidJobTransitionError, match="newest"):
        await world.retry()
    assert world.queue.published == []


async def test_two_cancels_at_once_settle_the_lesson_once(engine: AsyncEngine) -> None:
    world = await World.create(engine, JobStatus.PENDING)
    async with world.sessions() as holder:
        lessons, _, uow = world.parts(holder)
        await lessons.lock(world.lesson.id)
        both = [asyncio.create_task(world.cancel()) for _ in range(2)]
        await world.until_someone_waits_for_a_lock()
        await uow.commit()
    first, second = await asyncio.wait_for(asyncio.gather(*both), 5)
    job, lesson = await world.stored()
    assert first.status is second.status is JobStatus.CANCELLED
    assert job.version == 2
    assert (lesson.status, lesson.error_message) == (LessonStatus.FAILED, CANCELLED_MESSAGE)
