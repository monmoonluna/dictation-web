"""End to end: create a job, the worker processes it, read it back.

Real: PostgreSQL (repositories + one short transaction per state change), the
Redis queue, and the worker built by `build_worker` as `python -m app.worker`
does. Not covered: the transcript cache. Each test passes `FakeTranscriber`
directly, so A's `CachedTranscriber` and its Redis keys are bypassed; media is
`FakeMediaPreparer`. Splitting sentences is wave 4, so a successful job ends in
SEGMENTING after three changes: claim, TRANSCRIBING, SEGMENTING.

Skipped unless both TEST_DATABASE_URL and TEST_REDIS_URL are set.
"""

import os
import uuid

import pytest
import pytest_asyncio
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from app.application.commands.process_media import ProcessMediaCommand
from app.application.use_cases.submit_media_job import SubmitMediaJob
from app.domain.entities.job import Job
from app.domain.entities.lesson import Lesson
from app.domain.exceptions import MediaPreparationError
from app.domain.value_objects.job_error_kind import JobErrorKind
from app.domain.value_objects.job_status import JobStatus
from app.domain.value_objects.lesson_status import LessonStatus
from app.infrastructure.ai.fake_transcriber import FakeTranscriber
from app.infrastructure.database import models  # noqa: F401  (registers every model)
from app.infrastructure.database.base import Base
from app.infrastructure.database.repositories.sqlalchemy_job_repository import (
    SqlAlchemyJobRepository,
)
from app.infrastructure.database.repositories.sqlalchemy_lesson_repository import (
    SqlAlchemyLessonRepository,
)
from app.infrastructure.database.unit_of_work import SqlAlchemyUnitOfWork
from app.infrastructure.media.fake_media_preparer import FakeMediaPreparer
from app.infrastructure.messaging.redis_command_queue import RedisCommandQueue
from app.worker.__main__ import build_worker

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")
TEST_REDIS_URL = os.getenv("TEST_REDIS_URL")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not (TEST_DATABASE_URL and TEST_REDIS_URL),
        reason="TEST_DATABASE_URL and TEST_REDIS_URL are both needed",
    ),
]


@pytest_asyncio.fixture
async def engine():
    engine = create_async_engine(TEST_DATABASE_URL)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def redis():
    client = Redis.from_url(TEST_REDIS_URL, decode_responses=True)
    yield client
    await client.aclose()


@pytest.fixture
def queue_name() -> str:
    return f"test:e2e:{uuid.uuid4()}"  # one list per test, nothing shared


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
        owner_id=owner, title="t", source_type="upload", media_path="a.wav", language="en"
    )
    async with async_sessionmaker(bind=engine)() as session, session.begin():
        await SqlAlchemyLessonRepository(session).save(lesson)
    return lesson


async def submit(engine: AsyncEngine, redis: Redis, queue_name: str, lesson: Lesson) -> Job:
    """What the API request will do: one session, repositories + UnitOfWork + real queue."""
    async with async_sessionmaker(bind=engine, expire_on_commit=False)() as session:
        return await SubmitMediaJob(
            SqlAlchemyLessonRepository(session),
            SqlAlchemyJobRepository(session),
            RedisCommandQueue(redis, queue_name),
            SqlAlchemyUnitOfWork(session),
        ).execute(lesson.id, requested_by=lesson.owner_id)


async def read_back(engine: AsyncEngine, job_id: uuid.UUID) -> Job | None:
    async with async_sessionmaker(bind=engine)() as session:
        return await SqlAlchemyJobRepository(session).find_by_id(job_id)


async def test_a_submitted_job_is_taken_by_the_worker_and_read_back(
    engine: AsyncEngine, redis: Redis, queue_name: str
) -> None:
    lesson = await a_lesson(engine)
    job = await submit(engine, redis, queue_name, lesson)
    worker = build_worker(
        async_sessionmaker(bind=engine, expire_on_commit=False),
        redis,
        queue_name,
        poll_seconds=1,
        transcriber=FakeTranscriber(),  # no model download in CI
    )

    took_one = await worker.run_once()

    stored = await read_back(engine, job.id)
    assert took_one is True
    assert stored is not None
    assert (stored.status, stored.version) == (JobStatus.SEGMENTING, job.version + 3)


async def test_a_duplicate_command_changes_nothing_the_second_time(
    engine: AsyncEngine, redis: Redis, queue_name: str
) -> None:
    # The same command published twice (e.g. a client retry): two list items, two
    # workers' worth of messages, one winner. Each runs in its own committed session.
    lesson = await a_lesson(engine)
    job = await submit(engine, redis, queue_name, lesson)
    await RedisCommandQueue(redis, queue_name).publish(ProcessMediaCommand.for_job(job))
    worker = build_worker(
        async_sessionmaker(bind=engine, expire_on_commit=False),
        redis,
        queue_name,
        poll_seconds=1,
        transcriber=FakeTranscriber(),  # no model download in CI
    )

    assert await worker.run_once() is True
    assert await worker.run_once() is True  # taken off the queue, then ignored

    stored = await read_back(engine, job.id)
    assert stored is not None
    assert (stored.status, stored.version) == (JobStatus.SEGMENTING, job.version + 3)


async def test_a_job_that_fails_leaves_its_lesson_failed_and_resubmittable(
    engine: AsyncEngine, redis: Redis, queue_name: str
) -> None:
    # Review of wave 3, point 3: Job FAILED and Lesson FAILED in one transaction,
    # so SubmitMediaJob accepts the lesson again instead of seeing it PROCESSING.
    lesson = await a_lesson(engine)
    job = await submit(engine, redis, queue_name, lesson)
    worker = build_worker(
        async_sessionmaker(bind=engine, expire_on_commit=False),
        redis,
        queue_name,
        poll_seconds=1,
        preparer=FakeMediaPreparer(error=MediaPreparationError("corrupt file", permanent=True)),
        transcriber=FakeTranscriber(),
    )

    await worker.run_once()

    stored = await read_back(engine, job.id)
    async with async_sessionmaker(bind=engine)() as session:
        stored_lesson = await SqlAlchemyLessonRepository(session).find_by_id(lesson.id)
    assert stored is not None and stored_lesson is not None
    assert (stored.status, stored.error_kind) == (JobStatus.FAILED, JobErrorKind.PERMANENT)
    assert (stored_lesson.status, stored_lesson.error_message) == (
        LessonStatus.FAILED,
        "corrupt file",
    )
    again = await submit(engine, redis, queue_name, lesson)  # accepted, not 409
    assert again.status is JobStatus.PENDING


async def test_a_corrupt_job_row_drops_its_command_instead_of_requeueing_it(
    engine: AsyncEngine, redis: Redis, queue_name: str
) -> None:
    # Waiting never repairs a corrupt row, so putting the command back would only
    # repeat the same failure (and a full traceback) every back-off, forever. Run it
    # through the real worker: the command must leave Redis for good, and the next
    # (healthy) job must still be served.
    broken = await submit(engine, redis, queue_name, await a_lesson(engine))
    async with engine.begin() as connection:
        await connection.execute(
            text("UPDATE jobs SET error_kind = 'BOGUS' WHERE id = :id"), {"id": broken.id}
        )
    healthy = await submit(engine, redis, queue_name, await a_lesson(engine))
    worker = build_worker(
        async_sessionmaker(bind=engine, expire_on_commit=False), redis, queue_name, poll_seconds=1
    )

    assert await worker.run_once() is True  # the corrupt one (published first)
    assert await redis.llen(queue_name) == 1  # dropped, not put back: only the healthy one
    assert await worker.run_once() is True

    stored = await read_back(engine, healthy.id)
    assert stored is not None and stored.status is JobStatus.SEGMENTING
    assert await redis.llen(queue_name) == 0


async def test_the_demo_worker_does_not_go_through_the_transcript_cache(
    engine: AsyncEngine, redis: Redis, queue_name: str
) -> None:
    # Review of wave 3: behind CachedTranscriber a refused SET (or TTL=0, sent as
    # SET EX 0) failed a job whose transcription had succeeded. Until A fixes that,
    # the demo pair runs uncached: no transcript key is ever written.
    async for key in redis.scan_iter("transcript:v2:fake:v1:*"):
        await redis.delete(key)
    lesson = await a_lesson(engine)
    job = await submit(engine, redis, queue_name, lesson)
    worker = build_worker(
        async_sessionmaker(bind=engine, expire_on_commit=False), redis, queue_name, poll_seconds=1
    )

    await worker.run_once()

    stored = await read_back(engine, job.id)
    assert stored is not None and stored.status is JobStatus.SEGMENTING
    assert [key async for key in redis.scan_iter("transcript:v2:fake:v1:*")] == []
