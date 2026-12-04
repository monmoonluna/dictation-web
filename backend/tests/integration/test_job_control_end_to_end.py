"""Wave 5 demo as tests: real PostgreSQL, real Redis, the worker of `build_worker`."""

import uuid

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.application.ports.job_progress import JobProgress
from app.application.ports.media_preparer import MediaPreparer, PreparedMedia
from app.application.use_cases.cancel_media_job import CancelMediaJob
from app.application.use_cases.job_messages import CANCELLED_MESSAGE
from app.application.use_cases.retry_media_job import RetryMediaJob
from app.application.use_cases.watch_job import WatchJob
from app.domain.entities.job import Job
from app.domain.entities.lesson import Lesson
from app.domain.exceptions import MediaPreparationError
from app.domain.value_objects.job_status import JobStatus
from app.domain.value_objects.lesson_status import LessonStatus
from app.infrastructure.ai.fake_transcriber import FakeTranscriber
from app.infrastructure.database.job_transactions import SqlAlchemyJobTransactions
from app.infrastructure.database.repositories.sqlalchemy_job_repository import (
    SqlAlchemyJobRepository,
)
from app.infrastructure.database.repositories.sqlalchemy_lesson_repository import (
    SqlAlchemyLessonRepository,
)
from app.infrastructure.database.unit_of_work import SqlAlchemyUnitOfWork
from app.infrastructure.media.fake_media_preparer import DEFAULT_PREPARED
from app.infrastructure.messaging.redis_command_queue import RedisCommandQueue
from app.infrastructure.messaging.redis_job_progress import RedisJobProgressStore
from app.worker.__main__ import build_worker
from tests.integration import test_worker_end_to_end as e2e

pytestmark = e2e.pytestmark
engine, redis, queue_name = e2e.engine, e2e.redis, e2e.queue_name


class ScriptedPreparer(MediaPreparer):
    """Runs the next action of the script each time media is prepared."""

    def __init__(self, *script) -> None:  # type: ignore[no-untyped-def]
        self.script = list(script)

    async def prepare(self, lesson: Lesson) -> PreparedMedia:
        if self.script:
            await self.script.pop(0)()
        return DEFAULT_PREPARED


async def network_down() -> None:
    raise MediaPreparationError("network", permanent=False)


def worker(engine: AsyncEngine, redis: Redis, queue_name: str, preparer: MediaPreparer):  # type: ignore[no-untyped-def]
    return build_worker(
        async_sessionmaker(bind=engine, expire_on_commit=False),
        redis,
        queue_name,
        poll_seconds=0.1,
        preparer=preparer,
        transcriber=FakeTranscriber(),
    )


async def lesson_now(engine: AsyncEngine, lesson: Lesson) -> Lesson:
    async with async_sessionmaker(bind=engine)() as session:
        return await SqlAlchemyLessonRepository(session).find_by_id(lesson.id)


async def cancel(engine: AsyncEngine, job: Job) -> Job:
    async with async_sessionmaker(bind=engine, expire_on_commit=False)() as session:
        return await CancelMediaJob(
            SqlAlchemyLessonRepository(session),
            SqlAlchemyJobRepository(session),
            SqlAlchemyUnitOfWork(session),
        ).execute(job.id, job.owner_id)


async def test_cancel_between_two_steps_then_submit_again(
    engine: AsyncEngine, redis: Redis, queue_name: str
) -> None:
    lesson = await e2e.a_lesson(engine)
    job = await e2e.submit(engine, redis, queue_name, lesson)

    async def press_cancel() -> None:
        asked = await cancel(engine, job)
        assert (asked.status, asked.cancel_requested) == (JobStatus.DOWNLOADING, True)

    loop = worker(engine, redis, queue_name, ScriptedPreparer(press_cancel))
    await loop.run_once()
    stored, after = await e2e.read_back(engine, job.id), await lesson_now(engine, lesson)
    assert stored is not None and stored.status is JobStatus.CANCELLED
    assert (after.status, after.error_message) == (LessonStatus.FAILED, CANCELLED_MESSAGE)
    assert after.sentences == []

    again = await e2e.submit(engine, redis, queue_name, lesson)
    await loop.run_once()
    assert (await e2e.read_back(engine, again.id)).status is JobStatus.DONE


async def test_retry_after_a_failure_then_reconnect_to_the_progress(
    engine: AsyncEngine, redis: Redis, queue_name: str
) -> None:
    lesson = await e2e.a_lesson(engine)
    job = await e2e.submit(engine, redis, queue_name, lesson)
    loop = worker(engine, redis, queue_name, ScriptedPreparer(network_down))
    progress = RedisJobProgressStore(redis)
    watch = WatchJob(
        SqlAlchemyJobTransactions(async_sessionmaker(bind=engine, expire_on_commit=False)),
        progress,
    )

    async def connect():  # type: ignore[no-untyped-def]
        current = await watch.snapshot(job.id, job.owner_id, False)
        events = [e async for e in watch.follow(current, job.owner_id, False)]
        return events[-1]

    await loop.run_once()
    failed = await connect()
    assert failed.job.status is JobStatus.FAILED
    # Expires a day after its last event, even if nobody watches the end.
    assert 0 < await redis.ttl(f"job:seq:{job.id}") <= 24 * 60 * 60

    async with async_sessionmaker(bind=engine, expire_on_commit=False)() as session:
        await RetryMediaJob(
            SqlAlchemyLessonRepository(session),
            SqlAlchemyJobRepository(session),
            RedisCommandQueue(redis, queue_name),
            SqlAlchemyUnitOfWork(session),
        ).execute(job.id, job.owner_id)
    await loop.run_once()

    done = await connect()  # a new connection: only a snapshot, with a higher seq
    assert (done.job.status, done.job.attempt, done.percent) == (JobStatus.DONE, 2, 100)
    assert done.seq > failed.seq and done.job.version > failed.job.version
    assert await progress.load(job.id) == JobProgress(2, JobStatus.DONE, 100)
    assert await redis.ttl(f"job:seq:{job.id}") > 0
    assert (await lesson_now(engine, lesson)).status is LessonStatus.READY


async def test_the_redis_store_round_trips(redis: Redis) -> None:
    store, job_id = RedisJobProgressStore(redis), uuid.uuid4()
    await store.save(job_id, JobProgress(1, JobStatus.SEGMENTING, 90))
    assert await store.load(job_id) == JobProgress(1, JobStatus.SEGMENTING, 90)
    assert [await store.next_seq(job_id) for _ in range(2)] == [1, 2]
    await redis.delete(f"job:seq:{job_id}", f"job:progress:{job_id}")
