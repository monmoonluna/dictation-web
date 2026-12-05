"""Progress: what the worker reports, and what a watcher is told."""

import json
import uuid
from contextlib import asynccontextmanager

import pytest
from redis.exceptions import RedisError

from app.application.commands.process_media import ProcessMediaCommand
from app.application.handlers.process_media_handler import ProcessMediaHandler
from app.application.ports.job_progress import JobProgress
from app.application.use_cases.watch_job import WatchJob
from app.domain.entities.job import Job
from app.domain.entities.lesson import Lesson
from app.domain.exceptions import JobNotFoundError
from app.domain.ports.transcriber import TranscriptionProgress
from app.domain.value_objects.job_error_kind import JobErrorKind
from app.domain.value_objects.job_status import JobStatus
from app.infrastructure.ai.fake_transcriber import FakeTranscriber
from app.infrastructure.media.fake_media_preparer import FakeMediaPreparer
from app.infrastructure.memory.in_memory_job_progress import InMemoryJobProgressStore
from app.infrastructure.memory.in_memory_job_repository import InMemoryJobRepository
from app.infrastructure.memory.in_memory_job_transactions import InMemoryJobTransactions
from app.infrastructure.memory.in_memory_lesson_repository import InMemoryLessonRepository
from app.infrastructure.messaging.redis_job_progress import RedisJobProgressStore


class World:
    def __init__(self) -> None:
        self.lesson = Lesson.create(uuid.uuid4(), "t", "local_file", "a.wav", "en")
        self.lesson.mark_processing()
        self.job = Job.create(self.lesson.id, self.lesson.owner_id)
        self.owner = self.lesson.owner_id
        self.jobs = InMemoryJobRepository()
        self.jobs._jobs[self.job.id] = self.job
        self.transactions = InMemoryJobTransactions(
            self.jobs, InMemoryLessonRepository([self.lesson])
        )
        self.progress = InMemoryJobProgressStore()
        self.steps: list = []
        self.watch = WatchJob(self.transactions, self.progress, sleep=self.sleep)

    async def sleep(self, seconds: float) -> None:
        """Instead of waiting: let the next scripted change happen."""
        assert self.transactions.open == 0, "no database session while waiting"
        if not self.steps:
            raise AssertionError("the stream should have ended")
        step = self.steps.pop(0)
        if step:
            result = step()
            if hasattr(result, "__await__"):
                await result

    async def events(self, is_admin: bool = False):  # type: ignore[no-untyped-def]
        snapshot = await self.watch.snapshot(self.job.id, self.owner, is_admin)
        return [e async for e in self.watch.follow(snapshot, self.owner, is_admin)]

    def handler(self, store) -> ProcessMediaHandler:  # type: ignore[no-untyped-def]
        return ProcessMediaHandler(
            self.transactions, FakeMediaPreparer(), FakeTranscriber(), progress=store
        )


# --- worker side ----------------------------------------------------------------


async def test_the_worker_reports_each_stage_and_100_only_once_done() -> None:
    world = World()
    seen: list[tuple[int, JobStatus, int]] = []

    class Spy(InMemoryJobProgressStore):
        async def save(self, job_id: uuid.UUID, progress: JobProgress) -> None:
            assert world.transactions.open == 0, "reported before its commit"
            seen.append((progress.percent, progress.status, progress.attempt))

    await world.handler(Spy()).handle(ProcessMediaCommand.for_job(world.job))
    assert seen[0] == (10, JobStatus.TRANSCRIBING, 1)
    assert seen[-3:] == [
        (70, JobStatus.SEGMENTING, 1),
        (90, JobStatus.SEGMENTING, 1),
        (100, JobStatus.DONE, 1),
    ]


async def test_transcription_segments_report_progress_before_segmenting() -> None:
    world = World()
    seen: list[JobProgress] = []

    class Spy(InMemoryJobProgressStore):
        async def save(self, job_id: uuid.UUID, progress: JobProgress) -> None:
            assert world.transactions.open == 0
            seen.append(progress)

    result = await world.handler(Spy()).handle(ProcessMediaCommand.for_job(world.job))

    assert result is not None and result.status is JobStatus.DONE
    reports = [p for p in seen if p.status is JobStatus.TRANSCRIBING]
    assert len(reports) > 1
    assert reports[0].percent == 10 and reports[0].message is None
    assert all(10 < p.percent < 70 for p in reports[1:])
    assert [p.percent for p in reports[1:]] == sorted(p.percent for p in reports[1:])
    assert [p.message for p in reports[1:]] == [
        f"Transcribing segment {n}" for n in range(1, len(reports))
    ]


async def test_a_broken_progress_store_never_breaks_the_job() -> None:
    world = World()

    class Broken(InMemoryJobProgressStore):
        async def save(self, job_id: uuid.UUID, progress: JobProgress) -> None:
            raise RuntimeError("boom")

    job = await world.handler(Broken()).handle(ProcessMediaCommand.for_job(world.job))
    assert job is not None and job.status is JobStatus.DONE


# --- watcher side ---------------------------------------------------------------


async def test_a_finished_job_is_one_snapshot_and_the_end() -> None:
    world = World()
    world.job.cancel()
    (event,) = await world.events()
    assert (event.job.status, event.percent, event.seq) == (JobStatus.CANCELLED, 0, 1)


async def test_only_changes_are_sent_with_a_growing_seq() -> None:
    world = World()
    world.steps = [None, world.job.start, None, world.job.cancel, world.job.confirm_cancel]
    events = await world.events()
    assert [(e.job.status, e.job.version, e.seq) for e in events] == [
        (JobStatus.PENDING, 1, 1),
        (JobStatus.DOWNLOADING, 2, 2),
        (JobStatus.DOWNLOADING, 3, 3),
        (JobStatus.CANCELLED, 4, 4),
    ]
    assert events[2].message == "Cancelling"


async def test_a_change_of_progress_alone_is_sent() -> None:
    world = World()
    world.job.start()
    world.job.advance(JobStatus.SEGMENTING)

    async def ninety() -> None:
        await world.progress.save(world.job.id, JobProgress(1, JobStatus.SEGMENTING, 90))

    world.steps = [ninety, world.job.complete]
    assert [(e.percent, e.job.version) for e in await world.events()] == [
        (70, 3),
        (90, 3),
        (100, 4),
    ]


async def test_a_change_of_message_alone_is_sent() -> None:
    # api-contract.md 4.2: "Transcribing segment 12/28" -> "20/28" is a new event even
    # though neither the version nor the percent moved (Codex review).
    world = World()
    world.job.start()
    world.job.advance(JobStatus.TRANSCRIBING)

    def segment(n: int):  # type: ignore[no-untyped-def]
        async def save() -> None:
            record = JobProgress(1, JobStatus.TRANSCRIBING, 10, f"Transcribing segment {n}/28")
            await world.progress.save(world.job.id, record)

        return save

    world.steps = [segment(12), segment(20), world.job.cancel, world.job.confirm_cancel]
    events = await world.events()
    assert [(e.message, e.percent, e.job.version) for e in events] == [
        ("Transcribing", 10, 3),
        ("Transcribing segment 12/28", 10, 3),
        ("Transcribing segment 20/28", 10, 3),
        ("Cancelling", 10, 4),
        (None, 10, 5),
    ]
    assert [e.seq for e in events] == [1, 2, 3, 4, 5]


async def test_the_message_of_another_stage_is_not_shown() -> None:
    world = World()
    world.job.start()
    world.job.advance(JobStatus.SEGMENTING)
    stale = JobProgress(1, JobStatus.TRANSCRIBING, 10, "Transcribing segment 27/28")
    await world.progress.save(world.job.id, stale)
    snapshot = await world.watch.snapshot(world.job.id, world.owner, False)
    assert (snapshot.message, snapshot.percent) == ("Splitting into sentences", 70)


async def test_progress_of_an_earlier_attempt_or_stage_is_ignored() -> None:
    world = World()
    world.job.fail("x", JobErrorKind.TRANSIENT)
    world.job.retry()
    await world.progress.save(world.job.id, JobProgress(1, JobStatus.SEGMENTING, 90))
    assert (await world.watch.snapshot(world.job.id, world.owner, False)).percent == 0
    world.job.start()
    await world.progress.save(world.job.id, JobProgress(2, JobStatus.SEGMENTING, 90))
    assert (await world.watch.snapshot(world.job.id, world.owner, False)).percent == 0


async def test_the_same_stage_of_an_earlier_attempt_is_ignored() -> None:
    world = World()
    world.job.fail("x", JobErrorKind.TRANSIENT)
    world.job.retry()
    world.job.start()
    world.job.advance(JobStatus.SEGMENTING)
    await world.progress.save(world.job.id, JobProgress(1, JobStatus.SEGMENTING, 90))
    assert (await world.watch.snapshot(world.job.id, world.owner, False)).percent == 70


async def test_a_failed_job_keeps_the_progress_it_reached() -> None:
    world = World()
    await world.progress.save(world.job.id, JobProgress(1, JobStatus.SEGMENTING, 90))
    world.job.fail("x", JobErrorKind.TRANSIENT)
    (event,) = await world.events()
    assert (event.percent, event.job.error) == (90, "x")


async def test_the_seq_key_expires_a_day_after_its_last_event() -> None:
    # Codex review: a key was only expired by a stream that saw the end, so a job deleted
    # or watched by nobody kept its key forever. Each number now pushes the expiry back.
    class Redis:
        def __init__(self) -> None:
            self.calls: list[tuple] = []

        def pipeline(self, transaction: bool = True):  # type: ignore[no-untyped-def]
            assert transaction, "INCR and EXPIRE must go together"
            redis = self

            class Pipe:
                def incr(self, key: str) -> None:
                    redis.calls.append(("incr", key))

                def expire(self, key: str, seconds: int) -> None:
                    redis.calls.append(("expire", key, seconds))

                async def execute(self) -> list:
                    return [7, True]

                async def __aenter__(self):  # type: ignore[no-untyped-def]
                    return self

                async def __aexit__(self, *exc) -> None:  # type: ignore[no-untyped-def]
                    pass

            return Pipe()

    redis, job_id = Redis(), uuid.uuid4()
    assert await RedisJobProgressStore(redis).next_seq(job_id) == 7  # type: ignore[arg-type]
    key = f"job:seq:{job_id}"
    assert redis.calls == [("incr", key), ("expire", key, 24 * 60 * 60)]


async def test_the_stream_closes_when_seq_goes_backwards() -> None:
    world = World()
    world.progress.seqs[world.job.id] = 40
    world.steps = [world.progress.seqs.clear]
    world.steps.append(world.job.start)
    assert [e.seq for e in await world.events()] == [41]


def without_redis(world: World, answers: list[int | None]) -> None:
    """Redis answers these numbers, in order; None is an outage."""

    class Flaky(InMemoryJobProgressStore):
        async def next_seq(self, job_id: uuid.UUID) -> int | None:
            return answers.pop(0)

    world.watch = WatchJob(world.transactions, Flaky(), sleep=world.sleep)
    world.job.start()
    world.steps = [world.job.cancel, world.job.confirm_cancel]


@pytest.mark.parametrize(
    ("answers", "sent"),
    [
        ([None, None, None], [1, 2, 3]),  # down all along
        ([41, None, 42 + 1], [41, 42, 43]),  # a short outage
        ([41, None, 42], [41, 42]),  # its number was already used: close, client reconnects
    ],
)
async def test_seq_keeps_growing_through_a_redis_outage(
    answers: list[int | None], sent: list[int]
) -> None:
    # api-contract.md 4.2: every event has a number. The client forgets its pair on each
    # new connection, so a number only has to grow within one.
    world = World()
    without_redis(world, answers)
    assert [e.seq for e in await world.events()] == sent


async def test_a_deleted_job_ends_the_stream() -> None:
    world = World()
    world.steps = [world.jobs._jobs.clear]
    assert len(await world.events()) == 1


async def test_a_quiet_stream_is_kept_alive_and_closed_after_its_time() -> None:
    world = World()
    world.steps = [None] * 4
    world.watch = WatchJob(
        world.transactions,
        world.progress,
        sleep=world.sleep,
        poll_seconds=1,
        keep_alive_seconds=2,
        max_seconds=4,
    )
    assert [e is None for e in await world.events()] == [False, True, True]


async def test_someone_elses_job_looks_missing_but_an_admin_sees_it() -> None:
    world = World()
    with pytest.raises(JobNotFoundError):
        await world.watch.snapshot(world.job.id, uuid.uuid4(), False)
    assert await world.watch.snapshot(world.job.id, uuid.uuid4(), True)


async def test_a_database_error_ends_the_stream_quietly() -> None:
    world = World()

    def break_database() -> None:
        @asynccontextmanager
        async def broken():  # type: ignore[no-untyped-def]
            raise RuntimeError("down")
            yield

        world.transactions.begin = broken  # type: ignore[method-assign]

    world.steps = [break_database]
    assert len(await world.events()) == 1


# --- Redis adapter --------------------------------------------------------------


class DownRedis:
    def pipeline(self, transaction: bool = True):  # type: ignore[no-untyped-def]
        """Like redis-py: building a pipeline never fails, running it does."""

        class Pipe:
            def __getattr__(self, name: str):  # type: ignore[no-untyped-def]
                return lambda *args: None

            async def execute(self) -> list:
                raise RedisError("secret-host:6379")

            async def __aenter__(self):  # type: ignore[no-untyped-def]
                return self

            async def __aexit__(self, *exc) -> None:  # type: ignore[no-untyped-def]
                pass

        return Pipe()

    def __getattr__(self, name: str):  # type: ignore[no-untyped-def]
        async def fail(*args, **kwargs):  # type: ignore[no-untyped-def]
            raise RedisError("secret-host:6379")

        return fail


async def test_the_redis_store_swallows_an_outage() -> None:
    store = RedisJobProgressStore(DownRedis())  # type: ignore[arg-type]
    job_id = uuid.uuid4()
    await store.save(job_id, JobProgress(1, JobStatus.DONE, 100))
    assert await store.load(job_id) is None
    assert await store.next_seq(job_id) is None


@pytest.mark.parametrize(
    "raw", ["{", "[]", '{"attempt":1}', '{"attempt":1,"status":"X","percent":1}', "[" * 100_000]
)
async def test_an_unreadable_progress_record_counts_as_missing(raw: str) -> None:
    class Redis:
        async def get(self, key: str) -> str:
            return raw

    assert await RedisJobProgressStore(Redis()).load(uuid.uuid4()) is None  # type: ignore[arg-type]


async def test_the_redis_record_keeps_its_message() -> None:
    class Redis:
        value: str | None = None

        async def eval(self, script: str, keys: int, key: str, value: str, *_: int) -> None:
            self.value = value

        async def get(self, key: str) -> str | None:
            return self.value

    store, job_id = RedisJobProgressStore(Redis()), uuid.uuid4()  # type: ignore[arg-type]
    record = JobProgress(1, JobStatus.TRANSCRIBING, 10, "Transcribing segment 3/9")
    await store.save(job_id, record)
    assert await store.load(job_id) == record


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("missing", None),
        (None, None),
        (5, "unreadable"),
        (["x"], "unreadable"),
        ("x" * 201, "unreadable"),
    ],
)
async def test_a_record_with_an_odd_message(message: object, expected: str | None) -> None:
    data = {"attempt": 1, "status": "TRANSCRIBING", "percent": 10}
    if message != "missing":
        data["message"] = message  # type: ignore[assignment]

    class Redis:
        async def get(self, key: str) -> str:
            return json.dumps(data)

    loaded = await RedisJobProgressStore(Redis()).load(uuid.uuid4())  # type: ignore[arg-type]
    if expected == "unreadable":
        assert loaded is None
    else:
        assert loaded == JobProgress(1, JobStatus.TRANSCRIBING, 10)


@pytest.mark.parametrize("percent", [-1, 101, "5", True, None])
async def test_a_percent_out_of_range_counts_as_missing(percent: object) -> None:
    class Redis:
        async def get(self, key: str) -> str:
            return json.dumps({"attempt": 1, "status": "DONE", "percent": percent})

    assert await RedisJobProgressStore(Redis()).load(uuid.uuid4()) is None  # type: ignore[arg-type]


async def test_the_in_memory_store_ignores_a_report_from_an_older_attempt() -> None:
    store, job_id = InMemoryJobProgressStore(), uuid.uuid4()
    newer = JobProgress(2, JobStatus.TRANSCRIBING, 20)
    await store.save(job_id, newer)

    await store.save(job_id, JobProgress(1, JobStatus.TRANSCRIBING, 60))

    assert await store.load(job_id) == newer


async def test_a_stream_that_lost_its_slot_ends() -> None:
    world = World()  # a PENDING job: the stream would otherwise stay open
    world.steps = [None] * 5
    current = await world.watch.snapshot(world.job.id, world.owner, False)
    asked: list[bool] = []

    async def keep_going() -> bool:
        asked.append(True)
        return len(asked) < 3

    events = [e async for e in world.watch.follow(current, world.owner, False, keep_going)]

    assert len(events) == 1 and len(asked) == 3


class ScriptedTranscriber(FakeTranscriber):
    """Reports the given (seconds into 1000 s, time of the report) pairs."""

    def __init__(self, script: list[tuple[float, float]], clock: list[float]) -> None:
        super().__init__()
        self.script, self.clock = script, clock

    async def transcribe(self, media, options=None, on_progress=None):  # type: ignore[no-untyped-def]
        for number, (processed, at) in enumerate(self.script, start=1):
            self.clock[0] = at
            await on_progress(TranscriptionProgress(processed, 1000.0, number))
        return await super().transcribe(media, options)


async def test_segment_reports_are_written_at_most_once_a_second_unless_percent_moves() -> None:
    world = World()
    seen: list[str] = []

    class Spy(InMemoryJobProgressStore):
        async def save(self, job_id: uuid.UUID, progress: JobProgress) -> None:
            if progress.message:
                seen.append(progress.message)

    clock = [0.0]
    # (processed seconds, clock): same percent soon, same percent later, new percent soon
    script = [(100, 10.0), (101, 10.2), (102, 10.9), (103, 11.1), (500, 11.2)]
    handler = ProcessMediaHandler(
        world.transactions,
        FakeMediaPreparer(),
        ScriptedTranscriber(script, clock),
        progress=Spy(),
        clock=lambda: clock[0],
    )

    await handler.handle(ProcessMediaCommand.for_job(world.job))

    assert seen == [f"Transcribing segment {n}" for n in (1, 4, 5)]


async def test_a_long_message_is_cut_when_saved_not_lost() -> None:
    for store in (InMemoryJobProgressStore(), RedisJobProgressStore(RecordingRedis())):
        job_id = uuid.uuid4()
        await store.save(job_id, JobProgress(1, JobStatus.TRANSCRIBING, 20, "x" * 500))
        loaded = await store.load(job_id)
        assert loaded is not None and loaded.message == "x" * 200


class RecordingRedis:
    """Just enough of Redis for save and load."""

    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    async def eval(self, script, keys, key, value, *args):  # type: ignore[no-untyped-def]
        self.values[key] = value

    async def get(self, key: str) -> str | None:
        return self.values.get(key)
