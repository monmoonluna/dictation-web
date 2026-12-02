"""End to end, wave 2's acceptance test: create a job, the worker takes it, read it back.

Everything real: PostgreSQL (repositories + UnitOfWork), Redis (the queue), and
the worker exactly as `python -m app.worker` builds it (`build_worker`). Only the
media processing itself is not there yet (wave 3/4): the worker claims the job,
which moves it to DOWNLOADING.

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
        owner_id=owner, title="t", source_type="local_file", media_path="a.wav", language="en"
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
        async_sessionmaker(bind=engine, expire_on_commit=False), redis, queue_name, poll_seconds=1
    )

    took_one = await worker.run_once()

    stored = await read_back(engine, job.id)
    assert took_one is True
    assert stored is not None
    assert (stored.status, stored.version) == (JobStatus.DOWNLOADING, job.version + 1)


async def test_a_duplicate_command_changes_nothing_the_second_time(
    engine: AsyncEngine, redis: Redis, queue_name: str
) -> None:
    # The same command published twice (e.g. a client retry): two list items, two
    # workers' worth of messages, one winner. Each runs in its own committed session.
    lesson = await a_lesson(engine)
    job = await submit(engine, redis, queue_name, lesson)
    await RedisCommandQueue(redis, queue_name).publish(ProcessMediaCommand.for_job(job))
    worker = build_worker(
        async_sessionmaker(bind=engine, expire_on_commit=False), redis, queue_name, poll_seconds=1
    )

    assert await worker.run_once() is True
    assert await worker.run_once() is True  # taken off the queue, then ignored

    stored = await read_back(engine, job.id)
    assert stored is not None
    assert (stored.status, stored.version) == (JobStatus.DOWNLOADING, job.version + 1)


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
    assert stored is not None and stored.status is JobStatus.DOWNLOADING
    assert await redis.llen(queue_name) == 0
