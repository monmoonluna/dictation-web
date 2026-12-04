"""End to end: create a job, the worker processes it, read it back.

Real: PostgreSQL (repositories + one short transaction per state change), the
Redis queue, and the worker built by `build_worker` as `python -m app.worker`
does; media is `FakeMediaPreparer`. The transcript cache is covered by one test
only, `test_the_demo_worker_runs_through_the_transcript_cache`: it keeps the
default demo pair (A's `CachedTranscriber` over `FakeTranscriber`) and checks
real Redis for its own key. Every other test passes `FakeTranscriber` directly,
so it bypasses the cache and writes nothing to the shared Redis. A
successful job ends in DONE after four changes: claim, TRANSCRIBING, SEGMENTING,
DONE, and its lesson is READY with sentences.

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
from app.domain.ports.transcriber import TranscriptionOptions
from app.domain.value_objects.job_error_kind import JobErrorKind
from app.domain.value_objects.job_status import JobStatus
from app.domain.value_objects.lesson_status import LessonStatus
from app.infrastructure.ai.cached_transcriber import CachedTranscriber
from app.infrastructure.ai.fake_transcriber import FakeTranscriber
from app.infrastructure.cache.redis_cache import RedisCache
from app.infrastructure.database import models  # noqa: F401  (registers every model)
from app.infrastructure.database.base import Base
from app.infrastructure.database.repositories.sqlalchemy_job_repository import (
    SqlAlchemyJobRepository,
)
from app.infrastructure.database.repositories.sqlalchemy_lesson_repository import (
    SqlAlchemyLessonRepository,
)
from app.infrastructure.database.unit_of_work import SqlAlchemyUnitOfWork
from app.infrastructure.media.fake_media_preparer import DEFAULT_PREPARED, FakeMediaPreparer
from app.infrastructure.messaging.redis_command_queue import RedisCommandQueue, _encode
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


async def a_lesson(engine: AsyncEngine, language: str = "en") -> Lesson:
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
        owner_id=owner,
        title="t",
        source_type="local_file",
        media_path="a.wav",
        language=language,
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
        preparer=FakeMediaPreparer(),
        transcriber=FakeTranscriber(),  # no model download in CI
    )

    took_one = await worker.run_once()

    stored = await read_back(engine, job.id)
    assert took_one is True
    assert stored is not None
    assert (stored.status, stored.version) == (JobStatus.DONE, job.version + 4)


async def test_a_duplicate_command_changes_nothing_the_second_time(
    engine: AsyncEngine, redis: Redis, queue_name: str
) -> None:
    # The same command twice in the list: two workers' worth of messages, one winner.
    # `publish` adds no copy while one waits, but a copy can still appear (the waiting
    # mark expired under a long backlog), so push the second one by hand.
    # Each runs in its own committed session.
    lesson = await a_lesson(engine)
    job = await submit(engine, redis, queue_name, lesson)
    await redis.lpush(queue_name, _encode(ProcessMediaCommand.for_job(job)))
    worker = build_worker(
        async_sessionmaker(bind=engine, expire_on_commit=False),
        redis,
        queue_name,
        poll_seconds=1,
        preparer=FakeMediaPreparer(),
        transcriber=FakeTranscriber(),  # no model download in CI
    )

    assert await worker.run_once() is True
    assert await worker.run_once() is True  # taken off the queue, then ignored

    stored = await read_back(engine, job.id)
    assert stored is not None
    assert (stored.status, stored.version) == (JobStatus.DONE, job.version + 4)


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
        async_sessionmaker(bind=engine, expire_on_commit=False),
        redis,
        queue_name,
        poll_seconds=1,
        preparer=FakeMediaPreparer(),
        transcriber=FakeTranscriber(),  # this test is about corrupt rows: keep it off the cache
    )

    assert await worker.run_once() is True  # the corrupt one (published first)
    assert await redis.llen(queue_name) == 1  # dropped, not put back: only the healthy one
    assert await worker.run_once() is True

    stored = await read_back(engine, healthy.id)
    assert stored is not None and stored.status is JobStatus.DONE
    assert await redis.llen(queue_name) == 0


async def test_a_corrupt_lesson_row_fails_the_job_instead_of_requeueing_it(
    engine: AsyncEngine, redis: Redis, queue_name: str
) -> None:
    # Review of wave 3 (reproduced on PostgreSQL): a blank title breaks a Lesson rule,
    # the claim rolled back and the command went back to the queue on every run.
    lesson = await a_lesson(engine)
    job = await submit(engine, redis, queue_name, lesson)
    async with engine.begin() as connection:
        await connection.execute(
            text("UPDATE lessons SET title = '   ' WHERE id = :id"), {"id": lesson.id}
        )
    worker = build_worker(
        async_sessionmaker(bind=engine, expire_on_commit=False),
        redis,
        queue_name,
        poll_seconds=1,
        preparer=FakeMediaPreparer(),
        transcriber=FakeTranscriber(),
    )

    assert await worker.run_once() is True

    stored = await read_back(engine, job.id)
    assert stored is not None
    assert (stored.status, stored.error_kind) == (JobStatus.FAILED, JobErrorKind.PERMANENT)
    assert await redis.llen(queue_name) == 0


class CorruptsTheLessonThenFails(FakeMediaPreparer):
    """Between the claim and `_fail`: the lesson row goes bad, then preparing fails."""

    def __init__(self, engine: AsyncEngine) -> None:
        # Transient on purpose: the corrupt lesson must still make the job PERMANENT.
        super().__init__(error=MediaPreparationError("media timeout"))
        self._engine = engine

    async def prepare(self, lesson: Lesson):  # type: ignore[no-untyped-def]
        async with self._engine.begin() as connection:
            await connection.execute(
                text("UPDATE lessons SET title = '   ' WHERE id = :id"), {"id": lesson.id}
            )
        return await super().prepare(lesson)


async def test_a_lesson_corrupted_after_the_claim_does_not_leave_the_job_running(
    engine: AsyncEngine, redis: Redis, queue_name: str
) -> None:
    # Review of wave 3 (reproduced on PostgreSQL): `_fail` locks the lesson and met the
    # bad row; the command went back, the claim found 0 rows, the job stayed DOWNLOADING.
    lesson = await a_lesson(engine)
    job = await submit(engine, redis, queue_name, lesson)
    worker = build_worker(
        async_sessionmaker(bind=engine, expire_on_commit=False),
        redis,
        queue_name,
        poll_seconds=1,
        preparer=CorruptsTheLessonThenFails(engine),
        transcriber=FakeTranscriber(),
    )

    assert await worker.run_once() is True

    stored = await read_back(engine, job.id)
    assert stored is not None
    assert (stored.status, stored.error_kind) == (JobStatus.FAILED, JobErrorKind.PERMANENT)
    assert await redis.llen(queue_name) == 0


async def test_the_demo_worker_runs_through_the_transcript_cache(
    engine: AsyncEngine, redis: Redis, queue_name: str
) -> None:
    # build_worker with no preparer and no transcriber: the demo pair behind A's
    # CachedTranscriber. The Redis key proves the Decorator runs in the real path,
    # under the fake's own fingerprint (PR #25), apart from any Whisper entry.
    #
    # Isolation: Redis is shared and outlives a run, and the fake audio is always
    # the same bytes. A language unique to this run (the fake accepts any code, and
    # the language is part of the key) gives one key nobody else can write or
    # read; the test checks exactly that key and deletes only that key.
    language = f"t{uuid.uuid4().hex[:8]}"
    expected_key = CachedTranscriber(FakeTranscriber(), RedisCache(redis))._key(
        DEFAULT_PREPARED.audio, TranscriptionOptions(language=language, with_timestamps=True)
    )
    lesson = await a_lesson(engine, language=language)
    job = await submit(engine, redis, queue_name, lesson)
    worker = build_worker(
        async_sessionmaker(bind=engine, expire_on_commit=False), redis, queue_name, poll_seconds=1
    )

    try:
        assert await redis.exists(expected_key) == 0
        await worker.run_once()

        stored = await read_back(engine, job.id)
        assert stored is not None and stored.status is JobStatus.DONE
        assert await redis.exists(expected_key) == 1, "the demo transcript was not cached"
    finally:
        await redis.delete(expected_key)
