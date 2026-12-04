"""SweepJobs: resend forgotten PENDING commands, fail jobs stuck in a running step."""

import asyncio
import logging
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from app.application.commands.process_media import ProcessMediaCommand
from app.application.ports.job_progress import JobProgress
from app.application.ports.job_transactions import StoredLessonUnreadableError
from app.application.use_cases.job_messages import CANCELLED_MESSAGE, STUCK_MESSAGE
from app.application.use_cases.sweep_jobs import SweepJobs
from app.domain.entities.job import Job
from app.domain.entities.lesson import Lesson
from app.domain.value_objects.job_error_kind import JobErrorKind
from app.domain.value_objects.job_status import JobStatus
from app.domain.value_objects.lesson_status import LessonStatus
from app.infrastructure.memory.in_memory_job_progress import InMemoryJobProgressStore
from app.infrastructure.memory.in_memory_job_repository import InMemoryJobRepository
from app.infrastructure.memory.in_memory_job_transactions import InMemoryJobTransactions
from app.infrastructure.memory.in_memory_lesson_repository import InMemoryLessonRepository
from app.infrastructure.messaging.fake_command_queue import FakeCommandQueue
from app.worker.sweeper import run_sweeper

NOW = datetime(2026, 12, 3, 12, tzinfo=UTC)
PENDING_AFTER = timedelta(minutes=5)
STUCK_AFTER = timedelta(minutes=60)


class World:
    def __init__(self, batch: int = 10) -> None:
        self.jobs = InMemoryJobRepository()
        self.lessons = InMemoryLessonRepository()
        self.queue = FakeCommandQueue()
        self.sweep = SweepJobs(
            InMemoryJobTransactions(self.jobs, self.lessons),
            self.queue,
            pending_after=PENDING_AFTER,
            stuck_after=STUCK_AFTER,
            batch=batch,
            now=lambda: NOW,
        )

    async def job(self, age: timedelta, *, running: bool = False, cancel: bool = False) -> Job:
        lesson = Lesson.create(uuid.uuid4(), "t", "local_file", "a.wav", "en")
        lesson.mark_processing()
        await self.lessons.save(lesson)
        job = Job.create(lesson.id, lesson.owner_id)
        if running:
            job.start()
        if cancel:
            job.cancel()
        job.updated_at = NOW - age
        return await self.jobs.save(job)

    async def lesson_of(self, job: Job) -> Lesson:
        lesson = await self.lessons.find_by_id(job.lesson_id)
        assert lesson
        return lesson


async def test_an_old_pending_job_is_queued_again_and_not_changed() -> None:
    world = World()
    job = await world.job(timedelta(minutes=6))
    await world.sweep.execute()
    assert world.queue.published == [ProcessMediaCommand(job.id, 1)]
    assert await world.jobs.find_by_id(job.id) == job


async def test_a_quiet_pass_opens_one_transaction_per_list() -> None:
    # Codex review: an empty transaction was opened only to remember the cursor.
    world = World()
    transactions = InMemoryJobTransactions(world.jobs, world.lessons)
    world.sweep = SweepJobs(transactions, world.queue, now=lambda: NOW)
    await world.sweep.execute()
    assert transactions.begun == 2  # PENDING list, running list


async def test_a_fresh_job_is_left_alone() -> None:
    world = World()
    await world.job(timedelta(minutes=4))
    running = await world.job(timedelta(minutes=59), running=True)
    await world.sweep.execute()
    assert world.queue.published == []
    assert await world.jobs.find_by_id(running.id) == running


async def test_every_old_job_gets_its_turn_when_there_are_more_than_one_batch() -> None:
    world = World(batch=2)
    ids = {(await world.job(timedelta(minutes=6))).id for _ in range(5)}
    for _ in range(3):
        await world.sweep.execute()
    assert {command.job_id for command in world.queue.published} == ids


async def test_jobs_not_sent_because_the_queue_was_down_are_first_next_time() -> None:
    # Codex review: the cursor moved past the whole batch before anything was sent.
    world = World(batch=2)
    ids = sorted([(await world.job(timedelta(minutes=6))).id for _ in range(3)])
    world.queue.go_down()
    await world.sweep.execute()
    world.queue.come_back()
    await world.sweep.execute()
    assert [command.job_id for command in world.queue.published] == ids[:2]


async def test_a_dead_queue_does_not_stop_the_stuck_jobs_from_being_settled() -> None:
    world = World()
    pending = await world.job(timedelta(minutes=6))
    stuck = await world.job(timedelta(minutes=61), running=True)
    world.queue.go_down()
    await world.sweep.execute()
    assert (await world.jobs.find_by_id(stuck.id)).status is JobStatus.FAILED
    world.queue.come_back()
    await world.sweep.execute()
    assert [command.job_id for command in world.queue.published] == [pending.id]


async def test_a_stuck_job_fails_so_that_it_can_be_retried(
    caplog: pytest.LogCaptureFixture,
) -> None:
    world = World()
    job = await world.job(timedelta(minutes=61), running=True)
    with caplog.at_level(logging.WARNING):
        await world.sweep.execute()
    stored = await world.jobs.find_by_id(job.id)
    lesson = await world.lesson_of(job)
    assert (stored.status, stored.error, stored.error_kind) == (
        JobStatus.FAILED,
        STUCK_MESSAGE,
        JobErrorKind.TRANSIENT,
    )
    assert (lesson.status, lesson.error_message) == (LessonStatus.FAILED, STUCK_MESSAGE)
    assert str(job.id) in caplog.text


async def test_a_stuck_job_the_user_cancelled_ends_cancelled() -> None:
    world = World()
    job = await world.job(timedelta(minutes=61), running=True, cancel=True)
    await world.sweep.execute()
    assert (await world.jobs.find_by_id(job.id)).status is JobStatus.CANCELLED
    assert (await world.lesson_of(job)).error_message == CANCELLED_MESSAGE


async def test_a_job_that_moved_on_after_it_was_listed_is_not_failed() -> None:
    world = World()
    job = await world.job(timedelta(minutes=61), running=True)
    lock = world.lessons.lock

    async def worker_moves_first(lesson_id: uuid.UUID) -> Lesson | None:
        await world.jobs.advance(job.id, 1, JobStatus.DOWNLOADING, JobStatus.TRANSCRIBING)
        return await lock(lesson_id)

    world.lessons.lock = worker_moves_first  # type: ignore[method-assign]
    await world.sweep.execute()
    assert (await world.jobs.find_by_id(job.id)).status is JobStatus.TRANSCRIBING
    assert (await world.lesson_of(job)).status is LessonStatus.PROCESSING


async def test_a_corrupt_lesson_does_not_keep_the_job_stuck() -> None:
    world = World()
    job = await world.job(timedelta(minutes=61), running=True)

    async def corrupt(lesson_id: uuid.UUID) -> Lesson | None:
        raise StoredLessonUnreadableError("bad")

    world.lessons.lock = corrupt  # type: ignore[method-assign]
    await world.sweep.execute()
    assert (await world.jobs.find_by_id(job.id)).error_kind is JobErrorKind.PERMANENT


async def test_one_job_that_cannot_be_settled_does_not_stop_the_others() -> None:
    world = World()
    jobs = [await world.job(timedelta(minutes=61), running=True) for _ in range(2)]
    real = world.jobs.fail_running
    broken = min(job.id for job in jobs)

    async def flaky(job_id, *args):  # type: ignore[no-untyped-def]
        if job_id == broken:
            raise RuntimeError("bad row")
        return await real(job_id, *args)

    world.jobs.fail_running = flaky  # type: ignore[method-assign]
    await world.sweep.execute()
    statuses = {(await world.jobs.find_by_id(job.id)).status for job in jobs}
    assert statuses == {JobStatus.DOWNLOADING, JobStatus.FAILED}


async def test_the_sweeper_survives_an_error_and_stops_when_asked() -> None:
    stop = asyncio.Event()

    class Sweep:
        calls = 0

        async def execute(self) -> None:
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("database down")
            stop.set()

    sweep = Sweep()
    await asyncio.wait_for(run_sweeper(sweep, stop, interval_seconds=0.01), 2)
    assert sweep.calls == 2


async def test_a_job_still_waiting_in_the_queue_is_not_queued_twice() -> None:
    # Worker busy: the job stays PENDING over several passes, but its command is
    # still in the queue, so the queue must hold one copy, not one per pass.
    world = World()
    job = await world.job(PENDING_AFTER * 2)

    for _ in range(3):
        await world.sweep.execute()

    assert await world.queue.receive(0) == ProcessMediaCommand(job.id, 1)
    assert await world.queue.receive(0) is None


# --- a running job that still reports progress is alive --------------------------


async def _sweep_with(record_age: timedelta | None, **changes: object) -> JobStatus:
    world = World()
    job = await world.job(STUCK_AFTER + timedelta(minutes=1), running=True)
    progress = InMemoryJobProgressStore()
    if record_age is not None:
        record = JobProgress(job.attempt, job.status, 40, reported_at=NOW - record_age)
        await progress.save(job.id, replace(record, **changes))
    sweep = SweepJobs(
        InMemoryJobTransactions(world.jobs, world.lessons),
        world.queue,
        stuck_after=STUCK_AFTER,
        progress=progress,
        now=lambda: NOW,
    )

    await sweep.execute()

    found = await world.jobs.find_by_id(job.id)
    assert found
    return found.status


async def test_a_long_step_that_still_reports_is_not_failed() -> None:
    # Review: real transcription can pass 60 minutes without a status change.
    assert await _sweep_with(timedelta(minutes=1)) is JobStatus.DOWNLOADING


@pytest.mark.parametrize(
    ("record_age", "changes"),
    [
        (None, {}),  # no record: Redis down or nothing reported
        (STUCK_AFTER + timedelta(seconds=1), {}),  # reports stopped
        (timedelta(minutes=1), {"attempt": 9}),  # another run
        (timedelta(minutes=1), {"status": JobStatus.SEGMENTING}),  # another stage
    ],
)
async def test_without_a_fresh_report_of_this_step_the_job_is_failed(
    record_age: timedelta | None, changes: dict[str, object]
) -> None:
    assert await _sweep_with(record_age, **changes) is JobStatus.FAILED
