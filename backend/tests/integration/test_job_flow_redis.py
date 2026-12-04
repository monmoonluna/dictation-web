"""End to end, stage 2 of the job flow, with a real Redis in the middle.

    SubmitMediaJob -> RedisCommandQueue -> WorkerLoop -> ProcessMediaHandler -> Job

Jobs and lessons are in memory on purpose (one process, no database fixture),
so API and worker share one process here; the SQL version of this flow is
`test_worker_end_to_end.py`. What this proves is the part that is new in
stage 2: a command really travels through Redis and the worker starts the job.

Skipped unless TEST_REDIS_URL points at a disposable Redis.
"""

import asyncio
import os
import uuid
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from redis.asyncio import Redis

from app.application.commands.process_media import ProcessMediaCommand
from app.application.use_cases.submit_media_job import SubmitMediaJob
from app.domain.entities.job import Job
from app.domain.entities.lesson import Lesson
from app.domain.value_objects.job_status import JobStatus
from app.domain.value_objects.lesson_status import LessonStatus
from app.infrastructure.memory.in_memory_job_repository import InMemoryJobRepository
from app.infrastructure.memory.in_memory_lesson_repository import InMemoryLessonRepository
from app.infrastructure.memory.in_memory_unit_of_work import InMemoryUnitOfWork
from app.infrastructure.messaging.redis_command_queue import RedisCommandQueue
from app.worker.loop import WorkerLoop

TEST_REDIS_URL = os.getenv("TEST_REDIS_URL")

pytestmark = pytest.mark.skipif(not TEST_REDIS_URL, reason="TEST_REDIS_URL is not set")


class ClaimOnlyHandler:
    """Just enough handler for testing the loop: claims, nothing else."""

    def __init__(self, jobs: InMemoryJobRepository) -> None:
        self.jobs = jobs

    async def handle(self, command: ProcessMediaCommand) -> Job | None:
        return await self.jobs.claim(command.job_id, command.attempt)


@pytest_asyncio.fixture
async def queue() -> AsyncIterator[RedisCommandQueue]:
    client = Redis.from_url(TEST_REDIS_URL, decode_responses=True)
    name = f"test:flow:{uuid.uuid4()}"
    yield RedisCommandQueue(client, queue_name=name)
    await client.delete(name)
    await client.aclose()


async def test_a_submitted_job_travels_through_redis_and_is_started_by_the_worker(
    queue: RedisCommandQueue,
) -> None:
    owner_id = uuid.uuid4()
    lesson = Lesson.create(
        owner_id=owner_id, title="Demo", source_type="local_file", media_path="m.wav", language="en"
    )
    lessons = InMemoryLessonRepository([lesson])
    jobs = InMemoryJobRepository()

    # API side: accept the request and get a job id back at once.
    job = await SubmitMediaJob(lessons, jobs, queue, InMemoryUnitOfWork()).execute(
        lesson.id, requested_by=owner_id
    )
    waiting = await jobs.find_by_id(job.id)
    assert waiting is not None and waiting.status is JobStatus.PENDING

    # Worker side: pull the command out of Redis and start the job.
    worker = WorkerLoop(queue, ClaimOnlyHandler(jobs), poll_seconds=1, retry_delay_seconds=0)
    stop = asyncio.Event()
    task = asyncio.create_task(worker.run(stop))
    for _ in range(50):
        stored = await jobs.find_by_id(job.id)
        if stored is not None and stored.status is JobStatus.DOWNLOADING:
            break
        await asyncio.sleep(0.05)
    stop.set()
    await asyncio.wait_for(task, timeout=3)

    started = await jobs.find_by_id(job.id)
    assert started is not None
    assert started.status is JobStatus.DOWNLOADING
    stored_lesson = await lessons.find_by_id(lesson.id)
    assert stored_lesson is not None
    assert stored_lesson.status is LessonStatus.PROCESSING


async def test_a_command_for_a_cancelled_job_is_dropped_by_the_worker(
    queue: RedisCommandQueue,
) -> None:
    owner_id = uuid.uuid4()
    lesson = Lesson.create(
        owner_id=owner_id, title="Demo", source_type="local_file", media_path="m.wav", language="en"
    )
    jobs = InMemoryJobRepository()
    job = await SubmitMediaJob(
        InMemoryLessonRepository([lesson]), jobs, queue, InMemoryUnitOfWork()
    ).execute(lesson.id, requested_by=owner_id)
    cancelled = await jobs.find_by_id(job.id)
    assert cancelled is not None
    cancelled.cancel()  # the user cancels while the command still sits in Redis
    # Another request writes the cancelled job (the cancel use case comes in wave 5;
    # update() may not write job state, so the test replaces the row).
    await jobs.delete(cancelled.id)
    await jobs.save(cancelled)

    worker = WorkerLoop(queue, ClaimOnlyHandler(jobs), poll_seconds=1, retry_delay_seconds=0)
    assert await worker.run_once() is True  # the command was taken off the queue

    stored = await jobs.find_by_id(job.id)
    assert stored is not None
    assert stored.status is JobStatus.CANCELLED  # and the job was left alone
