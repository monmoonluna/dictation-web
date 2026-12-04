"""SubmitMediaJob: accept the work, queue a command, hand back a job id.

Everything runs on in-memory repositories and a fake queue: no Redis, no DB.
"""

import uuid

import pytest

from app.api.middleware.error_handlers import resolve_status_code
from app.application.commands.process_media import ProcessMediaCommand
from app.application.use_cases.submit_media_job import SubmitMediaJob
from app.domain.entities.job import Job
from app.domain.entities.lesson import Lesson
from app.domain.entities.sentence import Sentence
from app.domain.exceptions import (
    ForbiddenError,
    InvalidJobTransitionError,
    JobAlreadyRunningError,
    LessonNotFoundError,
    QueueUnavailableError,
)
from app.domain.value_objects.job_error_kind import JobErrorKind
from app.domain.value_objects.job_status import JobStatus
from app.domain.value_objects.lesson_status import LessonStatus
from app.domain.value_objects.lesson_visibility import LessonVisibility
from app.infrastructure.memory.in_memory_job_repository import InMemoryJobRepository
from app.infrastructure.memory.in_memory_lesson_repository import InMemoryLessonRepository
from app.infrastructure.memory.in_memory_unit_of_work import InMemoryUnitOfWork
from app.infrastructure.messaging.fake_command_queue import FakeCommandQueue


class World:
    """A tiny wiring helper so each test reads as one scenario."""

    def __init__(self) -> None:
        self.owner_id = uuid.uuid4()
        self.lesson = Lesson.create(
            owner_id=self.owner_id,
            title="Weather report",
            source_type="local_file",
            media_path="storage/media/abc.wav",
            language="en",
        )
        self.lessons = InMemoryLessonRepository([self.lesson])
        self.jobs = InMemoryJobRepository()
        self.queue = FakeCommandQueue()
        self.uow = InMemoryUnitOfWork()
        self.submit = SubmitMediaJob(self.lessons, self.jobs, self.queue, self.uow)


async def stored_jobs(world: World) -> list[Job]:
    return await world.jobs.find_all()


async def test_submitting_creates_a_pending_job_and_queues_its_command() -> None:
    world = World()

    job = await world.submit.execute(world.lesson.id, requested_by=world.owner_id)

    assert job.status is JobStatus.PENDING
    assert job.lesson_id == world.lesson.id
    assert job.owner_id == world.owner_id
    assert (await world.jobs.find_by_id(job.id)) is not None
    assert world.queue.published == [ProcessMediaCommand(job_id=job.id, attempt=1)]


async def test_submitting_marks_the_lesson_as_processing() -> None:
    world = World()

    await world.submit.execute(world.lesson.id, requested_by=world.owner_id)

    lesson = await world.lessons.find_by_id(world.lesson.id)
    assert lesson is not None
    assert lesson.status is LessonStatus.PROCESSING


async def test_an_unknown_lesson_is_rejected_and_nothing_is_queued() -> None:
    world = World()

    with pytest.raises(LessonNotFoundError):
        await world.submit.execute(uuid.uuid4(), requested_by=world.owner_id)

    assert world.queue.published == []
    assert await stored_jobs(world) == []


async def test_someone_elses_private_lesson_looks_missing_and_nothing_is_queued() -> None:
    # api-contract.md: a resource the caller may not see is a 404, never a 403,
    # or the answer would confirm that the id exists.
    world = World()

    with pytest.raises(LessonNotFoundError):
        await world.submit.execute(world.lesson.id, requested_by=uuid.uuid4())

    assert world.queue.published == []
    assert await stored_jobs(world) == []


async def test_someone_elses_public_lesson_is_forbidden_and_nothing_is_queued() -> None:
    # Public: the caller already knows it exists, so 403 leaks nothing (same rule as A's lessons).
    world = World()
    world.lesson.visibility = LessonVisibility.PUBLIC
    world.lessons = InMemoryLessonRepository([world.lesson])
    world.submit = SubmitMediaJob(world.lessons, world.jobs, world.queue, world.uow)

    with pytest.raises(ForbiddenError):
        await world.submit.execute(world.lesson.id, requested_by=uuid.uuid4())

    assert world.queue.published == []
    assert await stored_jobs(world) == []


async def test_a_lesson_already_being_processed_cannot_be_submitted_twice() -> None:
    world = World()
    await world.submit.execute(world.lesson.id, requested_by=world.owner_id)

    with pytest.raises(JobAlreadyRunningError) as refused:
        await world.submit.execute(world.lesson.id, requested_by=world.owner_id)

    assert refused.value.code == "JOB_ALREADY_RUNNING"  # api-contract.md: 409

    assert len(world.queue.published) == 1
    assert len(await stored_jobs(world)) == 1


async def test_a_ready_lesson_cannot_be_processed_again_and_nothing_changes() -> None:
    # Issue #50: new sentences would replace those a learner is practising, and the
    # answer would be scored against another sentence.
    world = World()
    world.lesson.attach_sentences([Sentence(0, "Old.", 0, 1)], 1.0)
    world.lessons = InMemoryLessonRepository([world.lesson])
    world.submit = SubmitMediaJob(world.lessons, world.jobs, world.queue, world.uow)

    with pytest.raises(InvalidJobTransitionError) as refused:
        await world.submit.execute(world.lesson.id, requested_by=world.owner_id)

    assert refused.value.code == "INVALID_JOB_TRANSITION"
    assert resolve_status_code(refused.value) == 409
    assert world.queue.published == []
    assert await stored_jobs(world) == []
    lesson = await world.lessons.find_by_id(world.lesson.id)
    assert lesson is not None
    assert (lesson.status, [s.text for s in lesson.sentences]) == (LessonStatus.READY, ["Old."])


async def test_a_failed_lesson_can_be_submitted_again() -> None:
    world = World()
    world.lesson.mark_failed("broken")
    world.lessons = InMemoryLessonRepository([world.lesson])
    world.submit = SubmitMediaJob(world.lessons, world.jobs, world.queue, world.uow)

    job = await world.submit.execute(world.lesson.id, requested_by=world.owner_id)

    assert job.status is JobStatus.PENDING


async def test_when_the_queue_is_down_the_job_fails_with_a_retryable_error() -> None:
    world = World()
    world.queue.go_down()

    with pytest.raises(QueueUnavailableError):
        await world.submit.execute(world.lesson.id, requested_by=world.owner_id)

    (job,) = await stored_jobs(world)
    assert job.status is JobStatus.FAILED
    assert job.error_kind is JobErrorKind.TRANSIENT
    assert job.error
    assert world.queue.published == []


async def test_the_stored_failed_job_keeps_the_version_the_entity_reached() -> None:
    # create (version 1) -> fail (version 2). If the update forgets `version`, the stored
    # copy says 1 while the entity says 2, and every later optimistic-lock write is off.
    world = World()
    world.queue.go_down()

    with pytest.raises(QueueUnavailableError):
        await world.submit.execute(world.lesson.id, requested_by=world.owner_id)

    (job,) = await stored_jobs(world)
    assert job.version == 2


async def test_when_the_queue_is_down_the_lesson_is_not_left_processing_forever() -> None:
    world = World()
    world.queue.go_down()

    with pytest.raises(QueueUnavailableError):
        await world.submit.execute(world.lesson.id, requested_by=world.owner_id)

    lesson = await world.lessons.find_by_id(world.lesson.id)
    assert lesson is not None
    assert lesson.status is LessonStatus.FAILED
    assert lesson.error_message


async def test_a_job_that_failed_to_queue_can_be_retried() -> None:
    world = World()
    world.queue.go_down()
    with pytest.raises(QueueUnavailableError):
        await world.submit.execute(world.lesson.id, requested_by=world.owner_id)
    (job,) = await stored_jobs(world)

    job.retry()

    assert job.status is JobStatus.PENDING
    assert job.attempt == 2


class QueueThatFailsAfter:
    """A queue whose publish runs `meanwhile` (another request acting) and then fails."""

    def __init__(self, meanwhile) -> None:  # type: ignore[no-untyped-def]
        self._meanwhile = meanwhile

    async def publish(self, command: ProcessMediaCommand) -> None:
        await self._meanwhile(command)
        raise QueueUnavailableError("redis down")

    async def receive(self, timeout_seconds: float) -> ProcessMediaCommand | None:
        return None


async def test_a_job_deleted_while_queueing_fails_quietly_as_zero_rows() -> None:
    # PART_C_DESIGN.md: the queue-failure write is a conditional update, and 0 rows
    # (the lesson was deleted, CASCADE took the job) is not an error of its own.
    world = World()

    async def user_deletes_the_lesson(command: ProcessMediaCommand) -> None:
        await world.jobs.delete(command.job_id)
        await world.lessons.delete(world.lesson.id)

    submit = SubmitMediaJob(
        world.lessons, world.jobs, QueueThatFailsAfter(user_deletes_the_lesson), world.uow
    )

    with pytest.raises(QueueUnavailableError):  # not KeyError
        await submit.execute(world.lesson.id, requested_by=world.owner_id)

    assert await stored_jobs(world) == []
    assert world.uow.commits == 1  # the job only: nothing to record, no second commit
    assert world.uow.rollbacks == 1  # releases the lock at once, does not wait for the request


async def test_a_job_cancelled_while_queueing_is_not_overwritten_with_failed() -> None:
    world = World()

    async def user_cancels(command: ProcessMediaCommand) -> None:
        job = await world.jobs.find_by_id(command.job_id)
        assert job is not None
        job.cancel()
        # Another request writes the cancelled job (the cancel use case comes in wave 5;
        # update() may not write job state, so the test replaces the row).
        await world.jobs.delete(job.id)
        await world.jobs.save(job)

    submit = SubmitMediaJob(world.lessons, world.jobs, QueueThatFailsAfter(user_cancels), world.uow)

    with pytest.raises(QueueUnavailableError):
        await submit.execute(world.lesson.id, requested_by=world.owner_id)

    (job,) = await stored_jobs(world)
    assert job.status is JobStatus.CANCELLED
    assert world.uow.rollbacks == 1  # nothing recorded: the lesson lock is released at once
    stored_lesson = await world.lessons.find_by_id(world.lesson.id)
    assert stored_lesson is not None
    assert (
        stored_lesson.status is LessonStatus.PROCESSING
    )  # untouched when fail_pending returns None
    assert world.uow.commits == 1


# --- transaction boundary: commit before the command leaves ---------------------


class QueueThatChecksTheCommit(FakeCommandQueue):
    """Records how many commits had happened when the command was published."""

    def __init__(self, uow: InMemoryUnitOfWork) -> None:
        super().__init__()
        self._uow = uow
        self.commits_at_publish: int | None = None

    async def publish(self, command: ProcessMediaCommand) -> None:
        self.commits_at_publish = self._uow.commits
        await super().publish(command)


async def test_the_job_is_committed_before_its_command_is_queued() -> None:
    # Redis and PostgreSQL are separate systems: a worker may take the command at
    # once, so the job must already be visible to other sessions by then.
    world = World()
    queue = QueueThatChecksTheCommit(world.uow)
    submit = SubmitMediaJob(world.lessons, world.jobs, queue, world.uow)

    await submit.execute(world.lesson.id, requested_by=world.owner_id)

    assert queue.commits_at_publish == 1


async def test_a_queue_failure_commits_the_recorded_failure() -> None:
    world = World()
    world.queue.go_down()

    with pytest.raises(QueueUnavailableError):
        await world.submit.execute(world.lesson.id, requested_by=world.owner_id)

    assert world.uow.commits == 2  # the job, then its failure


async def test_a_refused_request_commits_nothing() -> None:
    world = World()

    with pytest.raises(LessonNotFoundError):
        await world.submit.execute(uuid.uuid4(), requested_by=world.owner_id)

    assert world.uow.commits == 0
