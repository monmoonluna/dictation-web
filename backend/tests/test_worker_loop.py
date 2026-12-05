"""WorkerLoop: pulls commands off the queue and hands them to the handler.

Run against the fake queue and in-memory repository, so no Redis is needed.
"""

import asyncio
import uuid

from app.application.commands.process_media import ProcessMediaCommand
from app.domain.entities.job import Job
from app.domain.exceptions import QueueUnavailableError
from app.domain.value_objects.job_error_kind import JobErrorKind
from app.domain.value_objects.job_status import JobStatus
from app.infrastructure.memory.in_memory_job_repository import InMemoryJobRepository
from app.infrastructure.messaging.fake_command_queue import FakeCommandQueue
from app.worker.loop import WorkerLoop


class ClaimOnlyHandler:
    """Just enough handler for testing the loop: claims, nothing else."""

    def __init__(self, jobs: InMemoryJobRepository) -> None:
        self.jobs = jobs

    async def handle(self, command: ProcessMediaCommand) -> Job | None:
        return await self.jobs.claim(command.job_id, command.attempt)


class Setup:
    def __init__(self) -> None:
        self.queue = FakeCommandQueue()
        self.jobs = InMemoryJobRepository()
        self.loop = WorkerLoop(
            queue=self.queue,
            handler=ClaimOnlyHandler(self.jobs),
            poll_seconds=0,
            retry_delay_seconds=0,
        )

    async def queued_job(self) -> Job:
        job = Job.create(lesson_id=uuid.uuid4(), owner_id=uuid.uuid4())
        await self.jobs.save(job)
        await self.queue.publish(ProcessMediaCommand.for_job(job))
        return job


async def test_one_step_takes_a_command_and_starts_its_job() -> None:
    setup = Setup()
    job = await setup.queued_job()

    worked = await setup.loop.run_once()

    assert worked is True
    stored = await setup.jobs.find_by_id(job.id)
    assert stored is not None
    assert stored.status is JobStatus.DOWNLOADING


async def test_one_step_on_an_empty_queue_does_nothing() -> None:
    assert await Setup().loop.run_once() is False


async def test_a_stale_command_is_consumed_but_changes_nothing() -> None:
    setup = Setup()
    job = Job.create(lesson_id=uuid.uuid4(), owner_id=uuid.uuid4())
    job.cancel()
    await setup.jobs.save(job)
    await setup.queue.publish(ProcessMediaCommand.for_job(job))

    worked = await setup.loop.run_once()

    assert worked is True  # a command was taken off the queue...
    stored = await setup.jobs.find_by_id(job.id)
    assert stored is not None
    assert stored.status is JobStatus.CANCELLED  # ...and nothing was changed


async def test_a_queue_outage_does_not_kill_the_worker() -> None:
    setup = Setup()
    setup.queue.go_down()

    assert await setup.loop.run_once() is False  # no exception escapes


async def test_an_unexpected_handler_error_does_not_kill_the_worker() -> None:
    class Exploding(ClaimOnlyHandler):
        async def handle(self, command: ProcessMediaCommand) -> Job | None:
            raise RuntimeError("boom")

    setup = Setup()
    setup.loop = WorkerLoop(
        setup.queue, Exploding(setup.jobs), poll_seconds=0, retry_delay_seconds=0
    )
    await setup.queued_job()

    assert await setup.loop.run_once() is True  # the command was taken, the error was contained


async def test_running_processes_everything_then_stops_when_asked() -> None:
    setup = Setup()
    jobs = [await setup.queued_job() for _ in range(3)]
    stop = asyncio.Event()

    task = asyncio.create_task(setup.loop.run(stop))
    for _ in range(100):  # give the loop a few turns to drain the queue
        await asyncio.sleep(0)
    stop.set()
    await asyncio.wait_for(task, timeout=2)

    for job in jobs:
        stored = await setup.jobs.find_by_id(job.id)
        assert stored is not None
        assert stored.status is JobStatus.DOWNLOADING


async def test_running_recovers_after_the_queue_comes_back() -> None:
    setup = Setup()
    job = await setup.queued_job()
    setup.queue.go_down()
    stop = asyncio.Event()

    task = asyncio.create_task(setup.loop.run(stop))
    for _ in range(20):
        await asyncio.sleep(0)
    setup.queue.come_back()
    for _ in range(100):
        await asyncio.sleep(0)
    stop.set()
    await asyncio.wait_for(task, timeout=2)

    stored = await setup.jobs.find_by_id(job.id)
    assert stored is not None
    assert stored.status is JobStatus.DOWNLOADING


async def test_an_idle_worker_picks_up_new_work_without_the_outage_delay() -> None:
    # An empty queue already waited inside `receive`; sleeping the (long)
    # outage delay on top would make new commands wait for no reason.
    setup = Setup()
    setup.loop = WorkerLoop(
        setup.queue, ClaimOnlyHandler(setup.jobs), poll_seconds=0, retry_delay_seconds=10
    )
    stop = asyncio.Event()
    task = asyncio.create_task(setup.loop.run(stop))
    for _ in range(5):
        await asyncio.sleep(0)  # the loop finds the queue empty

    job = await setup.queued_job()
    for _ in range(100):
        stored = await setup.jobs.find_by_id(job.id)
        if stored is not None and stored.status is JobStatus.DOWNLOADING:
            break
        await asyncio.sleep(0.01)
    stop.set()
    await asyncio.wait_for(task, timeout=2)

    stored = await setup.jobs.find_by_id(job.id)
    assert stored is not None
    assert stored.status is JobStatus.DOWNLOADING


class BuggyQueue(FakeCommandQueue):
    """An adapter with a bug: receive raises something that is not the port's error."""

    def __init__(self, failures: int) -> None:
        super().__init__()
        self.failures = failures

    async def receive(self, timeout_seconds: float) -> ProcessMediaCommand | None:
        if self.failures:
            self.failures -= 1
            raise AttributeError("adapter bug")
        return await super().receive(timeout_seconds)


async def test_an_unexpected_queue_error_does_not_kill_the_worker() -> None:
    # Defence in depth: the decoder is fixed, but any future adapter bug must be
    # logged and waited out like an outage, not end the long-running worker.
    setup = Setup()
    setup.loop = WorkerLoop(
        BuggyQueue(failures=1),
        ClaimOnlyHandler(setup.jobs),
        poll_seconds=0,
        retry_delay_seconds=0,
    )

    assert await setup.loop.run_once() is False


async def test_running_keeps_serving_after_an_unexpected_queue_error() -> None:
    setup = Setup()
    queue = BuggyQueue(failures=2)
    setup.queue = queue
    setup.loop = WorkerLoop(
        queue, ClaimOnlyHandler(setup.jobs), poll_seconds=0, retry_delay_seconds=0
    )
    job = await setup.queued_job()
    stop = asyncio.Event()

    task = asyncio.create_task(setup.loop.run(stop))
    for _ in range(100):
        await asyncio.sleep(0)
    stop.set()
    await asyncio.wait_for(task, timeout=2)

    stored = await setup.jobs.find_by_id(job.id)
    assert stored is not None and stored.status is JobStatus.DOWNLOADING


async def test_stopping_does_not_wait_out_the_outage_backoff() -> None:
    # `docker compose stop` sends SIGTERM and kills after 10 s: a worker resting
    # 30 s after an outage must still stop at once when asked.
    setup = Setup()
    setup.queue.go_down()
    setup.loop = WorkerLoop(
        setup.queue, ClaimOnlyHandler(setup.jobs), poll_seconds=0, retry_delay_seconds=30
    )
    stop = asyncio.Event()

    task = asyncio.create_task(setup.loop.run(stop))
    await asyncio.sleep(0.05)  # now resting after the outage
    stop.set()

    await asyncio.wait_for(task, timeout=1)


class FailsFirst(ClaimOnlyHandler):
    """A transient failure (e.g. PostgreSQL restarting) on the first `failures` calls."""

    def __init__(self, jobs: InMemoryJobRepository, failures: int) -> None:
        super().__init__(jobs)
        self.failures = failures
        self.calls = 0

    async def handle(self, command: ProcessMediaCommand) -> Job | None:
        self.calls += 1
        if self.failures:
            self.failures -= 1
            raise RuntimeError("database unreachable")
        return await super().handle(command)


async def test_a_handler_failure_puts_the_command_back_on_the_queue() -> None:
    # BRPOP already removed the command; dropping it would leave the job PENDING forever.
    setup = Setup()
    setup.loop = WorkerLoop(
        setup.queue, FailsFirst(setup.jobs, failures=1), poll_seconds=0, retry_delay_seconds=0
    )
    job = await setup.queued_job()

    await setup.loop.run_once()  # fails, command goes back
    await setup.loop.run_once()  # succeeds

    stored = await setup.jobs.find_by_id(job.id)
    assert stored is not None
    assert stored.status is JobStatus.DOWNLOADING


async def test_running_backs_off_after_a_handler_failure() -> None:
    # Without a pause the loop would spin on a broken database, failing every command.
    setup = Setup()
    handler = FailsFirst(setup.jobs, failures=1_000)
    setup.loop = WorkerLoop(setup.queue, handler, poll_seconds=0, retry_delay_seconds=30)
    await setup.queued_job()
    stop = asyncio.Event()

    task = asyncio.create_task(setup.loop.run(stop))
    for _ in range(100):
        await asyncio.sleep(0)
    stop.set()
    await asyncio.wait_for(task, timeout=2)  # the back-off also ends at once on stop

    assert handler.calls == 1


async def test_a_command_is_kept_until_the_queue_takes_it_back() -> None:
    # The handler fails while Redis is down too, so putting the command back fails as
    # well. The worker must keep it and retry, not drop the job's only command.
    setup = Setup()

    class FailsWhileQueueGoesDown(ClaimOnlyHandler):
        async def handle(self, command: ProcessMediaCommand) -> Job | None:
            setup.queue.go_down()
            raise RuntimeError("database unreachable")

    job = await setup.queued_job()
    setup.loop = WorkerLoop(
        setup.queue, FailsWhileQueueGoesDown(setup.jobs), poll_seconds=0, retry_delay_seconds=0
    )
    await setup.loop.run_once()  # handler fails, put-back fails too

    setup.queue.come_back()
    setup.loop._handler = ClaimOnlyHandler(setup.jobs)  # the database is back as well
    await setup.loop.run_once()  # put back, then taken and handled

    stored = await setup.jobs.find_by_id(job.id)
    assert stored is not None
    assert stored.status is JobStatus.DOWNLOADING


async def test_stopping_tries_once_more_to_put_back_a_held_command() -> None:
    # Redis came back during the back-off, then the stop signal arrived before the
    # next step. Exiting without one last try would lose a command it could have sent.
    setup = Setup()

    class FailsWhileQueueGoesDown(ClaimOnlyHandler):
        async def handle(self, command: ProcessMediaCommand) -> Job | None:
            setup.queue.go_down()
            raise RuntimeError("database unreachable")

    job = await setup.queued_job()
    setup.loop = WorkerLoop(
        setup.queue, FailsWhileQueueGoesDown(setup.jobs), poll_seconds=0, retry_delay_seconds=30
    )
    stop = asyncio.Event()
    task = asyncio.create_task(setup.loop.run(stop))
    for _ in range(20):  # handler fails, put-back fails, the loop is now resting
        await asyncio.sleep(0)
    setup.queue.come_back()
    stop.set()
    await asyncio.wait_for(task, timeout=2)

    assert await setup.queue.receive(0) == ProcessMediaCommand.for_job(job)


class RefusesWrites(FakeCommandQueue):
    """Redis under `maxmemory` + `noeviction`: LPUSH (flagged denyoom) is
    refused, BRPOP still works."""

    refuse_writes = False

    async def publish(self, command: ProcessMediaCommand) -> None:
        if self.refuse_writes:
            raise QueueUnavailableError("OOM command not allowed")
        await super().publish(command)

    async def put_back(self, command: ProcessMediaCommand) -> None:
        if self.refuse_writes:
            raise QueueUnavailableError("OOM command not allowed")
        await super().put_back(command)


async def test_a_held_command_does_not_stop_the_worker_taking_other_jobs() -> None:
    setup = Setup()
    setup.queue = RefusesWrites()
    first = await setup.queued_job()
    second = await setup.queued_job()
    setup.queue.refuse_writes = True
    setup.loop = WorkerLoop(
        setup.queue, FailsFirst(setup.jobs, failures=1), poll_seconds=0, retry_delay_seconds=0
    )

    await setup.loop.run_once()  # first fails and cannot be put back: held
    await setup.loop.run_once()  # reads still work, so the second job is taken

    stored = await setup.jobs.find_by_id(second.id)
    assert stored is not None and stored.status is JobStatus.DOWNLOADING
    assert (await setup.jobs.find_by_id(first.id)).status is JobStatus.PENDING  # type: ignore[union-attr]


async def test_the_worker_stops_taking_work_once_it_holds_too_many_commands() -> None:
    # Bounded: if every command fails and none can be put back, memory must not grow.
    setup = Setup()
    setup.queue = RefusesWrites()
    for _ in range(3):
        await setup.queued_job()
    setup.queue.refuse_writes = True
    handler = FailsFirst(setup.jobs, failures=1_000)
    setup.loop = WorkerLoop(setup.queue, handler, poll_seconds=0, retry_delay_seconds=0, max_held=2)

    for _ in range(3):
        await setup.loop.run_once()

    assert handler.calls == 2  # the third command stays safely in the queue


async def test_a_refused_put_back_is_a_warning_without_a_traceback(caplog) -> None:  # type: ignore[no-untyped-def]
    # Expected and retried every step while Redis refuses writes: a traceback each
    # time would drown the log (the adapter already logged the Redis detail).
    import logging

    setup = Setup()
    setup.queue = RefusesWrites()
    await setup.queued_job()
    setup.queue.refuse_writes = True
    setup.loop = WorkerLoop(
        setup.queue, FailsFirst(setup.jobs, failures=1), poll_seconds=0, retry_delay_seconds=0
    )

    with caplog.at_level(logging.WARNING, logger="app.worker.loop"):
        await setup.loop.run_once()

    put_back = [r for r in caplog.records if "put job" in r.getMessage()]
    assert put_back and all(r.levelno == logging.WARNING and r.exc_info is None for r in put_back)


async def test_the_log_gives_the_status_the_job_was_left_in(caplog) -> None:  # type: ignore[no-untyped-def]
    # A handler can return a FAILED or CANCELLED job: "started" would be wrong.
    import logging

    class FailsTheJob(ClaimOnlyHandler):
        async def handle(self, command):  # type: ignore[no-untyped-def]
            job = await super().handle(command)
            assert job is not None
            job.fail("broken media", JobErrorKind.PERMANENT)
            return job

    setup = Setup()
    job = await setup.queued_job()
    loop = WorkerLoop(setup.queue, FailsTheJob(setup.jobs), poll_seconds=0)

    with caplog.at_level(logging.INFO, logger="app.worker.loop"):
        await loop.run_once()

    assert f"handled job {job.id} (attempt 1): now FAILED" in caplog.messages


class MarkLeftBehind(FakeCommandQueue):
    """Like Redis after a failed mark delete: publish thinks a copy still waits."""

    async def publish(self, command: ProcessMediaCommand) -> None:
        if command in self.published:
            return  # silently "already queued"
        await super().publish(command)


async def test_a_failed_command_goes_back_even_if_the_queue_thinks_it_still_waits() -> None:
    setup = Setup()
    setup.queue = MarkLeftBehind()
    job = await setup.queued_job()
    failing = WorkerLoop(
        setup.queue, FailsFirst(setup.jobs, failures=1), poll_seconds=0, retry_delay_seconds=0
    )

    await failing.run_once()

    assert await setup.queue.receive(0) == ProcessMediaCommand.for_job(job)
