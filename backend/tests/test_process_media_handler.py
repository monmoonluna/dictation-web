"""ProcessMediaHandler: the "kitchen" that takes an order slip off the queue.

For now it only claims the attempt. The real processing steps (transcribe,
segment) are added in later steps; what is tested here is that a slip is acted
on once, and only when it is still valid.
"""

import asyncio
import uuid

from app.application.commands.process_media import ProcessMediaCommand
from app.application.handlers.process_media_handler import ProcessMediaHandler
from app.domain.entities.job import Job
from app.domain.value_objects.job_error_kind import JobErrorKind
from app.domain.value_objects.job_status import JobStatus
from app.infrastructure.memory.in_memory_job_repository import InMemoryJobRepository


async def pending_job(repo: InMemoryJobRepository) -> Job:
    job = Job.create(lesson_id=uuid.uuid4(), owner_id=uuid.uuid4())
    await repo.save(job)
    return job


async def test_a_valid_command_starts_the_job() -> None:
    repo = InMemoryJobRepository()
    job = await pending_job(repo)

    claimed = await ProcessMediaHandler(repo).handle(ProcessMediaCommand.for_job(job))

    assert claimed is not None
    assert claimed.status is JobStatus.DOWNLOADING
    stored = await repo.find_by_id(job.id)
    assert stored is not None
    assert stored.status is JobStatus.DOWNLOADING


async def test_a_command_for_an_unknown_job_is_ignored() -> None:
    handler = ProcessMediaHandler(InMemoryJobRepository())

    assert await handler.handle(ProcessMediaCommand(uuid.uuid4(), 1)) is None


async def test_a_duplicate_delivery_is_ignored() -> None:
    repo = InMemoryJobRepository()
    job = await pending_job(repo)
    handler = ProcessMediaHandler(repo)
    command = ProcessMediaCommand.for_job(job)

    first = await handler.handle(command)
    second = await handler.handle(command)

    assert first is not None
    assert second is None


async def test_a_leftover_command_from_an_earlier_attempt_is_ignored() -> None:
    repo = InMemoryJobRepository()
    job = Job.create(lesson_id=uuid.uuid4(), owner_id=uuid.uuid4())
    old_command = ProcessMediaCommand.for_job(job)  # attempt 1
    job.start()
    job.fail("timeout", JobErrorKind.TRANSIENT)
    job.retry()  # attempt 2 is now the live one
    await repo.save(job)

    result = await ProcessMediaHandler(repo).handle(old_command)

    assert result is None
    stored = await repo.find_by_id(job.id)
    assert stored is not None
    assert stored.status is JobStatus.PENDING


async def test_a_command_for_a_cancelled_job_is_ignored() -> None:
    repo = InMemoryJobRepository()
    job = Job.create(lesson_id=uuid.uuid4(), owner_id=uuid.uuid4())
    job.cancel()
    await repo.save(job)

    result = await ProcessMediaHandler(repo).handle(ProcessMediaCommand.for_job(job))

    assert result is None
    stored = await repo.find_by_id(job.id)
    assert stored is not None
    assert stored.status is JobStatus.CANCELLED


async def test_two_workers_with_the_same_command_only_one_proceeds() -> None:
    repo = InMemoryJobRepository()
    job = await pending_job(repo)
    command = ProcessMediaCommand.for_job(job)

    results = await asyncio.gather(
        ProcessMediaHandler(repo).handle(command),
        ProcessMediaHandler(repo).handle(command),
    )

    assert sum(result is not None for result in results) == 1
