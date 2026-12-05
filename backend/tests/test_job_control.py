"""Retry and cancel use cases, on in-memory repositories and a fake queue."""

import uuid
from datetime import timedelta

import pytest

from app.application.commands.process_media import ProcessMediaCommand
from app.application.use_cases.cancel_media_job import CancelMediaJob
from app.application.use_cases.job_messages import CANCELLED_MESSAGE
from app.application.use_cases.retry_media_job import RetryMediaJob
from app.domain.entities.job import Job
from app.domain.entities.lesson import Lesson
from app.domain.entities.sentence import Sentence
from app.domain.exceptions import (
    InvalidJobTransitionError,
    JobAlreadyRunningError,
    JobNotFoundError,
    QueueUnavailableError,
)
from app.domain.value_objects.job_error_kind import JobErrorKind
from app.domain.value_objects.job_status import JobStatus
from app.domain.value_objects.lesson_status import LessonStatus
from app.infrastructure.memory.in_memory_job_repository import InMemoryJobRepository
from app.infrastructure.memory.in_memory_lesson_repository import InMemoryLessonRepository
from app.infrastructure.memory.in_memory_unit_of_work import InMemoryUnitOfWork
from app.infrastructure.messaging.fake_command_queue import FakeCommandQueue


class CommitSpyQueue(FakeCommandQueue):
    """Remembers how many commits had happened when a command left."""

    def __init__(self, uow: InMemoryUnitOfWork) -> None:
        super().__init__()
        self.uow = uow
        self.commits_at_publish: list[int] = []

    async def publish(self, command: ProcessMediaCommand) -> None:
        self.commits_at_publish.append(self.uow.commits)
        await super().publish(command)


class World:
    def __init__(self, status: JobStatus, kind: JobErrorKind = JobErrorKind.TRANSIENT) -> None:
        self.lesson = Lesson.create(uuid.uuid4(), "t", "local_file", "a.wav", "en")
        self.lesson.mark_processing()
        self.job = Job.create(self.lesson.id, self.lesson.owner_id)
        if status is JobStatus.CANCELLED:
            self.job.cancel()
            self.lesson.mark_failed("x")
        elif status is JobStatus.FAILED:
            self.job.fail("network", kind)
            self.lesson.mark_failed("network")
        elif status is not JobStatus.PENDING:
            self.job.start()
            if status in (JobStatus.SEGMENTING, JobStatus.DONE):
                self.job.advance(JobStatus.SEGMENTING)
            if status is JobStatus.DONE:
                self.job.complete()
                self.make_ready()
        self.lessons = InMemoryLessonRepository([self.lesson])
        self.jobs = InMemoryJobRepository()
        self.jobs._jobs[self.job.id] = self.job
        self.uow = InMemoryUnitOfWork()
        self.queue = CommitSpyQueue(self.uow)
        self.owner = self.lesson.owner_id
        self.retry = RetryMediaJob(self.lessons, self.jobs, self.queue, self.uow)
        self.cancel = CancelMediaJob(self.lessons, self.jobs, self.uow)

    def make_ready(self) -> None:
        self.lesson.attach_sentences([Sentence(0, "hi", 0.0, 1.0)], 1.0)

    async def stored(self) -> tuple[Job, Lesson]:
        job = await self.jobs.find_by_id(self.job.id)
        lesson = await self.lessons.find_by_id(self.lesson.id)
        assert job and lesson
        return job, lesson


# --- retry ---------------------------------------------------------------------


async def test_retry_starts_the_next_attempt_and_queues_it_after_the_commit() -> None:
    world = World(JobStatus.FAILED)

    job = await world.retry.execute(world.job.id, world.owner)

    stored, lesson = await world.stored()
    assert (job.status, job.attempt) == (JobStatus.PENDING, 2)
    assert (stored.status, stored.attempt, stored.error) == (JobStatus.PENDING, 2, None)
    assert (lesson.status, lesson.error_message) == (LessonStatus.PROCESSING, None)
    assert world.queue.published == [ProcessMediaCommand(world.job.id, 2)]
    assert world.queue.commits_at_publish == [1]


@pytest.mark.parametrize("action", ["retry", "cancel"])
async def test_someone_elses_job_looks_missing(action: str) -> None:
    world = World(JobStatus.FAILED)
    with pytest.raises(JobNotFoundError):
        await getattr(world, action).execute(world.job.id, uuid.uuid4())
    assert (await world.stored())[0].status is JobStatus.FAILED


@pytest.mark.parametrize("action", ["retry", "cancel"])
async def test_a_job_whose_lesson_is_gone_looks_missing(action: str) -> None:
    world = World(JobStatus.FAILED)
    await world.lessons.delete(world.lesson.id)
    with pytest.raises(JobNotFoundError):
        await getattr(world, action).execute(world.job.id, world.owner)


async def test_retry_is_refused_while_the_lesson_has_another_job() -> None:
    world = World(JobStatus.FAILED)
    world.lesson.mark_processing()
    with pytest.raises(JobAlreadyRunningError):
        await world.retry.execute(world.job.id, world.owner)
    assert world.queue.published == []


async def test_retry_of_an_old_job_cannot_replace_a_ready_lesson() -> None:
    world = World(JobStatus.FAILED)
    world.make_ready()
    with pytest.raises(InvalidJobTransitionError):
        await world.retry.execute(world.job.id, world.owner)
    job, lesson = await world.stored()
    assert (job.status, lesson.status) == (JobStatus.FAILED, LessonStatus.READY)
    assert world.queue.published == []


async def test_a_permanent_failure_is_not_retried() -> None:
    world = World(JobStatus.FAILED, JobErrorKind.PERMANENT)
    with pytest.raises(InvalidJobTransitionError):
        await world.retry.execute(world.job.id, world.owner)
    assert (await world.stored())[1].status is LessonStatus.FAILED


async def test_the_database_rule_one_running_job_per_lesson_refuses_a_retry() -> None:
    world = World(JobStatus.FAILED)
    other = Job.create(world.lesson.id, world.owner)
    other.created_at = world.job.created_at - timedelta(seconds=1)  # the retried one is newest
    await world.jobs.save(other)
    with pytest.raises(JobAlreadyRunningError):
        await world.retry.execute(world.job.id, world.owner)
    assert (await world.stored())[0].status is JobStatus.FAILED


async def test_retry_with_the_queue_down_fails_job_and_lesson_again() -> None:
    world = World(JobStatus.FAILED)
    world.queue.go_down()
    with pytest.raises(QueueUnavailableError):
        await world.retry.execute(world.job.id, world.owner)
    job, lesson = await world.stored()
    assert (job.status, job.attempt, job.error_kind) == (
        JobStatus.FAILED,
        2,
        JobErrorKind.TRANSIENT,
    )
    assert lesson.status is LessonStatus.FAILED


# --- cancel --------------------------------------------------------------------


async def test_cancelling_a_waiting_job_settles_job_and_lesson() -> None:
    world = World(JobStatus.PENDING)
    job = await world.cancel.execute(world.job.id, world.owner)
    _, lesson = await world.stored()
    assert job.status is JobStatus.CANCELLED
    assert (lesson.status, lesson.error_message) == (LessonStatus.FAILED, CANCELLED_MESSAGE)
    assert world.uow.commits == 1


async def test_cancelling_a_running_job_only_raises_the_flag() -> None:
    world = World(JobStatus.DOWNLOADING)
    job = await world.cancel.execute(world.job.id, world.owner)
    _, lesson = await world.stored()
    assert (job.status, job.cancel_requested) == (JobStatus.DOWNLOADING, True)
    assert lesson.status is LessonStatus.PROCESSING


async def test_cancelling_twice_changes_nothing_more() -> None:
    world = World(JobStatus.DOWNLOADING)
    first = await world.cancel.execute(world.job.id, world.owner)
    second = await world.cancel.execute(world.job.id, world.owner)
    assert second.version == first.version


@pytest.mark.parametrize("status", [JobStatus.FAILED, JobStatus.CANCELLED])
async def test_cancelling_an_old_job_leaves_a_busy_lesson_alone(status: JobStatus) -> None:
    world = World(status)
    world.lesson.mark_processing()  # a newer job is running
    job = await world.cancel.execute(world.job.id, world.owner)
    assert job.status is JobStatus.CANCELLED
    assert (await world.stored())[1].status is LessonStatus.PROCESSING


async def test_a_finished_job_cannot_be_cancelled() -> None:
    world = World(JobStatus.DONE)
    with pytest.raises(InvalidJobTransitionError):
        await world.cancel.execute(world.job.id, world.owner)
    assert (await world.stored())[1].status is LessonStatus.READY


async def test_only_the_newest_job_of_a_lesson_can_be_retried() -> None:
    world = World(JobStatus.FAILED)
    newer = Job.create(world.lesson.id, world.owner)
    newer.created_at = world.job.created_at + timedelta(seconds=1)
    newer.fail("network", JobErrorKind.TRANSIENT)
    world.jobs._jobs[newer.id] = newer

    with pytest.raises(InvalidJobTransitionError, match="newest"):
        await world.retry.execute(world.job.id, world.owner)
    assert world.queue.published == []

    assert (await world.retry.execute(newer.id, world.owner)).attempt == 2
