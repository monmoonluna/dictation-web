"""ProcessMediaHandler: the receiver of `ProcessMediaCommand` .

claim -> prepare media -> TRANSCRIBING (or straight to SEGMENTING with captions)
-> transcribe -> SEGMENTING -> pipeline -> DONE. Everything runs on
in-memory repositories and fakes: no database, no FFmpeg, no Whisper.
"""

import asyncio
import uuid

import pytest

from app.application.commands.process_media import ProcessMediaCommand
from app.application.handlers.process_media_handler import (
    NO_SENTENCE_MESSAGE,
    SEGMENTING_FAILED_MESSAGE,
    UNEXPECTED_FAILURE_MESSAGE,
    UNREADABLE_LESSON_MESSAGE,
    ProcessMediaHandler,
)
from app.application.pipeline.context import PipelineContext
from app.application.pipeline.handler import PipelineHandler
from app.application.ports.job_transactions import StoredLessonUnreadableError
from app.application.ports.media_preparer import PreparedMedia
from app.application.use_cases.job_messages import CANCELLED_MESSAGE
from app.domain.entities.job import Job
from app.domain.entities.lesson import Lesson
from app.domain.entities.sentence import Sentence
from app.domain.exceptions import (
    InvalidJobTransitionError,
    MediaPreparationError,
    TranscriptionFailedError,
)
from app.domain.ports.media_source import MediaFile
from app.domain.ports.transcriber import (
    TranscriberPort,
    TranscriptionOptions,
    TranscriptionProgressCallback,
    TranscriptionResult,
    TranscriptSegment,
)
from app.domain.value_objects.job_error_kind import JobErrorKind
from app.domain.value_objects.job_status import JobStatus
from app.domain.value_objects.lesson_status import LessonStatus
from app.infrastructure.ai.fake_transcriber import FakeTranscriber
from app.infrastructure.media.fake_media_preparer import DEFAULT_PREPARED, FakeMediaPreparer
from app.infrastructure.memory.in_memory_job_repository import InMemoryJobRepository
from app.infrastructure.memory.in_memory_job_transactions import InMemoryJobTransactions
from app.infrastructure.memory.in_memory_lesson_repository import InMemoryLessonRepository

AUDIO = MediaFile(buffer=b"wav", mime_type="audio/wav", filename="a.wav")


class SpyMediaPreparer(FakeMediaPreparer):
    """The fake, plus the lessons it was asked for (only tests need the history)."""

    def __init__(
        self, prepared: PreparedMedia = DEFAULT_PREPARED, *, error: Exception | None = None
    ) -> None:
        super().__init__(prepared, error=error)
        self.prepared_lessons: list[uuid.UUID] = []

    async def prepare(self, lesson: Lesson) -> PreparedMedia:
        self.prepared_lessons.append(lesson.id)
        return await super().prepare(lesson)


class World:
    def __init__(
        self,
        preparer: SpyMediaPreparer | None = None,
        transcriber: TranscriberPort | None = None,
    ) -> None:
        self.jobs = InMemoryJobRepository()
        self.lessons = InMemoryLessonRepository()
        self.transactions = InMemoryJobTransactions(self.jobs, self.lessons)
        self.preparer = preparer or SpyMediaPreparer(PreparedMedia(AUDIO, 8.0))
        self.transcriber = transcriber or FakeTranscriber()
        self.handler = ProcessMediaHandler(
            self.transactions, self.preparer, self.transcriber, write_retry_delays=(0, 0)
        )

    async def pending_job(self, *, language: str = "en") -> Job:
        lesson = Lesson.create(
            owner_id=uuid.uuid4(),
            title="t",
            source_type="local_file",
            media_path="a.mp3",
            language=language,
        )
        lesson.mark_processing()  # as SubmitMediaJob leaves it
        await self.lessons.save(lesson)
        job = Job.create(lesson_id=lesson.id, owner_id=lesson.owner_id)
        await self.jobs.save(job)
        return job

    async def stored(self, job: Job) -> Job:
        found = await self.jobs.find_by_id(job.id)
        assert found is not None
        return found


class RecordingTranscriber(TranscriberPort):
    """Remembers what it was asked and whether a transaction was open at the time."""

    # Required by TranscriberPort once A's PR #25 lands; harmless before.
    fingerprint = "test:v1"

    def __init__(self, transactions: InMemoryJobTransactions | None = None) -> None:
        self.calls: list[tuple[MediaFile, TranscriptionOptions | None]] = []
        self.transactions = transactions
        self.open_during_call: list[int] = []

    async def transcribe(
        self,
        media: MediaFile,
        options: TranscriptionOptions | None = None,
        on_progress: TranscriptionProgressCallback | None = None,
    ) -> TranscriptionResult:
        self.calls.append((media, options))
        if self.transactions is not None:
            self.open_during_call.append(self.transactions.open)
        return TranscriptionResult("Hi.", "en", 1.0, [TranscriptSegment("Hi.", 0.0, 1.0)])


class OpenTransactionsPreparer(SpyMediaPreparer):
    def __init__(self, transactions: InMemoryJobTransactions) -> None:
        super().__init__(PreparedMedia(AUDIO, 8.0))
        self.transactions = transactions
        self.open_during_call: list[int] = []

    async def prepare(self, lesson: Lesson) -> PreparedMedia:
        self.open_during_call.append(self.transactions.open)
        return await super().prepare(lesson)


class FailingTranscriber(TranscriberPort):
    # Required by TranscriberPort once A's PR #25 lands; harmless before.
    fingerprint = "test:v1"

    def __init__(self, error: Exception) -> None:
        self.error = error

    async def transcribe(
        self,
        media: MediaFile,
        options: TranscriptionOptions | None = None,
        on_progress: TranscriptionProgressCallback | None = None,
    ) -> TranscriptionResult:
        raise self.error


# --- the happy paths -------------------------------------------------------------


async def test_without_captions_the_job_is_transcribed_and_done() -> None:
    transcriber = RecordingTranscriber()
    world = World(transcriber=transcriber)
    job = await world.pending_job(language="vi")

    result = await world.handler.handle(ProcessMediaCommand.for_job(job))

    assert result is not None and result.status is JobStatus.DONE
    # claim, TRANSCRIBING, SEGMENTING, DONE: one version each.
    assert (await world.stored(job)).version == job.version + 4
    assert transcriber.calls == [(AUDIO, TranscriptionOptions(language="vi", with_timestamps=True))]


async def test_timed_captions_skip_transcription() -> None:
    captions = (TranscriptSegment("Hello.", 0.0, 1.0),)
    transcriber = RecordingTranscriber()
    world = World(
        preparer=SpyMediaPreparer(PreparedMedia(AUDIO, 8.0, captions=captions)),
        transcriber=transcriber,
    )
    job = await world.pending_job()

    result = await world.handler.handle(ProcessMediaCommand.for_job(job))

    assert result is not None and result.status is JobStatus.DONE
    assert (await world.stored(job)).version == job.version + 3
    assert transcriber.calls == []


async def test_the_preparer_is_asked_for_the_job_lesson() -> None:
    world = World()
    job = await world.pending_job()

    await world.handler.handle(ProcessMediaCommand.for_job(job))

    assert world.preparer.prepared_lessons == [job.lesson_id]


async def test_long_work_runs_outside_any_transaction() -> None:
    # A transcription can take minutes: holding the claim's row lock that long would
    # block a cancel or a retry. Every state change is its own short transaction.
    world = World()
    transcriber = RecordingTranscriber(world.transactions)
    preparer = OpenTransactionsPreparer(world.transactions)
    world.handler = ProcessMediaHandler(
        world.transactions, preparer, transcriber, write_retry_delays=(0, 0)
    )
    job = await world.pending_job()

    await world.handler.handle(ProcessMediaCommand.for_job(job))

    assert preparer.open_during_call == [0]
    assert transcriber.open_during_call == [0]
    assert world.transactions.open == 0
    assert world.transactions.begun == 4  # claim, advance, advance, complete


# --- commands that must be ignored (wave 2 rules still hold) ---------------------


async def test_a_command_for_an_unknown_job_is_ignored() -> None:
    world = World()
    assert await world.handler.handle(ProcessMediaCommand(uuid.uuid4(), 1)) is None
    assert world.preparer.prepared_lessons == []


async def test_a_duplicate_delivery_is_processed_once() -> None:
    world = World()
    job = await world.pending_job()
    command = ProcessMediaCommand.for_job(job)

    first = await world.handler.handle(command)
    second = await world.handler.handle(command)

    assert first is not None
    assert second is None
    assert len(world.preparer.prepared_lessons) == 1


async def test_a_leftover_command_from_an_earlier_attempt_is_ignored() -> None:
    world = World()
    job = await world.pending_job()
    old_command = ProcessMediaCommand.for_job(job)  # attempt 1
    await world.jobs.delete(job.id)
    job.start()
    job.fail("timeout", JobErrorKind.TRANSIENT)
    job.retry()  # attempt 2 is now the live one
    await world.jobs.save(job)

    assert await world.handler.handle(old_command) is None
    assert (await world.stored(job)).status is JobStatus.PENDING


async def test_two_workers_racing_for_one_command_process_it_once() -> None:
    world = World()
    job = await world.pending_job()
    command = ProcessMediaCommand.for_job(job)

    results = await asyncio.gather(world.handler.handle(command), world.handler.handle(command))

    assert sum(result is not None for result in results) == 1
    assert len(world.preparer.prepared_lessons) == 1


# --- cancellation at a checkpoint -------------------------------------------------


class CancelDuring(SpyMediaPreparer):
    """Simulates a user pressing cancel while the media is being prepared."""

    def __init__(self, world: World) -> None:
        super().__init__(PreparedMedia(AUDIO, 8.0))
        self.world = world

    async def prepare(self, lesson: Lesson) -> PreparedMedia:
        stored = self.world.jobs._jobs[next(iter(self.world.jobs._jobs))]
        stored.cancel()  # only raises the flag on a running job
        return await super().prepare(lesson)


async def test_a_cancel_requested_during_preparation_stops_before_transcribing() -> None:
    world = World()
    transcriber = RecordingTranscriber()
    world.handler = ProcessMediaHandler(
        world.transactions, CancelDuring(world), transcriber, write_retry_delays=(0, 0)
    )
    job = await world.pending_job()

    result = await world.handler.handle(ProcessMediaCommand.for_job(job))

    assert result is not None and result.status is JobStatus.CANCELLED
    assert transcriber.calls == []


# --- failures: the job records why, and whether a retry can help ------------------


@pytest.mark.parametrize(
    ("permanent", "kind"), [(True, JobErrorKind.PERMANENT), (False, JobErrorKind.TRANSIENT)]
)
async def test_a_preparation_error_fails_the_job_with_its_kind(
    permanent: bool, kind: JobErrorKind
) -> None:
    error = MediaPreparationError("corrupt file", permanent=permanent)
    world = World(preparer=SpyMediaPreparer(error=error))
    job = await world.pending_job()

    result = await world.handler.handle(ProcessMediaCommand.for_job(job))

    assert result is not None
    assert (result.status, result.error_kind, result.error) == (
        JobStatus.FAILED,
        kind,
        "corrupt file",
    )
    assert await world.stored(job) == result


async def test_a_transcription_failure_is_permanent() -> None:
    world = World(transcriber=FailingTranscriber(TranscriptionFailedError("no speech")))
    job = await world.pending_job()

    result = await world.handler.handle(ProcessMediaCommand.for_job(job))

    assert result is not None
    assert (result.status, result.error_kind) == (JobStatus.FAILED, JobErrorKind.PERMANENT)


async def test_an_unexpected_provider_error_is_transient() -> None:
    world = World(transcriber=FailingTranscriber(TimeoutError("model server timed out")))
    job = await world.pending_job()

    result = await world.handler.handle(ProcessMediaCommand.for_job(job))

    assert result is not None
    assert (result.status, result.error_kind) == (JobStatus.FAILED, JobErrorKind.TRANSIENT)
    assert result.error == UNEXPECTED_FAILURE_MESSAGE  # the raw text stays in the log


async def test_a_job_whose_lesson_is_gone_fails_permanently() -> None:
    # In SQL the lesson delete cascades to the job, so this is mostly the in-memory
    # case; the handler must still not crash on it.
    world = World()
    job = await world.pending_job()
    await world.lessons.delete(job.lesson_id)

    result = await world.handler.handle(ProcessMediaCommand.for_job(job))

    assert result is not None
    assert (result.status, result.error_kind) == (JobStatus.FAILED, JobErrorKind.PERMANENT)
    assert world.preparer.prepared_lessons == []


class UnreadableLessons(InMemoryLessonRepository):
    """A stored lesson row that breaks a Lesson rule, as the SQL adapter reports it."""

    async def find_by_id(self, entity_id: uuid.UUID) -> Lesson | None:
        raise StoredLessonUnreadableError(f"Lesson {entity_id} is stored in an invalid state")


async def test_a_job_whose_lesson_row_is_corrupt_fails_permanently_in_the_claim() -> None:
    # Review of wave 3: raising here rolled the claim back and the loop put the command
    # back forever. A corrupt row never heals, so the job fails PERMANENT in the claim's
    # own transaction, without touching the unreadable lesson.
    world = World()
    job = await world.pending_job()
    world.transactions = InMemoryJobTransactions(world.jobs, UnreadableLessons())
    world.handler = ProcessMediaHandler(
        world.transactions, world.preparer, world.transcriber, write_retry_delays=(0, 0)
    )

    result = await world.handler.handle(ProcessMediaCommand.for_job(job))

    assert result is not None
    assert (result.status, result.error_kind) == (JobStatus.FAILED, JobErrorKind.PERMANENT)
    assert result.error == "The lesson data cannot be read"
    assert world.transactions.begun == 1
    assert world.preparer.prepared_lessons == []


class LessonCorruptedAfterClaim(InMemoryLessonRepository):
    """Readable at the claim, unreadable when `_fail` locks it afterwards."""

    async def lock(self, entity_id: uuid.UUID) -> Lesson | None:
        raise StoredLessonUnreadableError(f"Lesson {entity_id} is stored in an invalid state")


@pytest.mark.parametrize("permanent", [True, False])
async def test_a_lesson_corrupted_after_the_claim_still_lets_the_job_fail(permanent: bool) -> None:
    # Review of wave 3: `_fail` locks the lesson first; an unreadable row there made the
    # write raise, the loop put the command back, the claim found 0 rows and dropped it:
    # the job stayed DOWNLOADING for good. The job must still be recorded FAILED.
    world = World(
        preparer=SpyMediaPreparer(error=MediaPreparationError("bad", permanent=permanent))
    )
    job = await world.pending_job()
    lessons = LessonCorruptedAfterClaim()
    lessons._lessons = world.lessons._lessons
    world.transactions = InMemoryJobTransactions(world.jobs, lessons)
    world.handler = ProcessMediaHandler(
        world.transactions, world.preparer, world.transcriber, write_retry_delays=(0, 0)
    )

    result = await world.handler.handle(ProcessMediaCommand.for_job(job))

    assert result is not None
    assert (result.status, result.error_kind) == (JobStatus.FAILED, JobErrorKind.PERMANENT)
    # Whatever the media error was: a retry would meet the same corrupt lesson.
    assert result.error == "The lesson data cannot be read"


# --- the lesson follows a failed job (review of wave 3, point 3) --------------------


async def test_a_failed_job_marks_its_lesson_failed_so_it_can_be_resubmitted() -> None:
    error = MediaPreparationError("corrupt file", permanent=True)
    world = World(preparer=SpyMediaPreparer(error=error))
    job = await world.pending_job()

    await world.handler.handle(ProcessMediaCommand.for_job(job))

    lesson = await world.lessons.find_by_id(job.lesson_id)
    assert lesson is not None
    assert (lesson.status, lesson.error_message) == (LessonStatus.FAILED, "corrupt file")


async def test_the_lesson_is_locked_before_the_job_when_failing() -> None:
    # Same order as SubmitMediaJob and ON DELETE CASCADE: Lesson -> Job, or deadlock.
    world = World(preparer=SpyMediaPreparer(error=MediaPreparationError("bad")))
    job = await world.pending_job()
    order: list[str] = []
    lock, fail = world.lessons.lock, world.jobs.fail_running

    async def lock_spy(*args):  # type: ignore[no-untyped-def]
        order.append("lesson")
        return await lock(*args)

    async def fail_spy(*args):  # type: ignore[no-untyped-def]
        order.append("job")
        return await fail(*args)

    world.lessons.lock, world.jobs.fail_running = lock_spy, fail_spy  # type: ignore[method-assign]
    await world.handler.handle(ProcessMediaCommand.for_job(job))

    assert order == ["lesson", "job"]


async def test_a_cancel_confirmed_at_a_checkpoint_releases_the_lesson() -> None:
    # Provisional until A and E decide: FAILED with a fixed text. PROCESSING would
    # refuse every later submission of the lesson.
    world = World()
    world.handler = ProcessMediaHandler(
        world.transactions, CancelDuring(world), RecordingTranscriber(), write_retry_delays=(0, 0)
    )
    job = await world.pending_job()

    await world.handler.handle(ProcessMediaCommand.for_job(job))

    lesson = await world.lessons.find_by_id(job.lesson_id)
    assert lesson is not None
    assert (lesson.status, lesson.error_message) == (LessonStatus.FAILED, CANCELLED_MESSAGE)


async def test_a_failure_that_loses_to_a_cancel_releases_the_lesson_as_cancelled() -> None:
    class CancelThenFail(CancelDuring):
        async def prepare(self, lesson: Lesson) -> PreparedMedia:
            await super().prepare(lesson)
            raise MediaPreparationError("boom")

    world = World()
    world.handler = ProcessMediaHandler(
        world.transactions, CancelThenFail(world), RecordingTranscriber(), write_retry_delays=(0, 0)
    )
    job = await world.pending_job()

    result = await world.handler.handle(ProcessMediaCommand.for_job(job))

    lesson = await world.lessons.find_by_id(job.lesson_id)
    assert result is not None and result.status is JobStatus.CANCELLED
    assert lesson is not None
    assert (lesson.status, lesson.error_message) == (LessonStatus.FAILED, CANCELLED_MESSAGE)


async def test_a_checkpoint_locks_the_lesson_before_the_job() -> None:
    world = World()
    job = await world.pending_job()
    order: list[str] = []
    lock, advance = world.lessons.lock, world.jobs.advance

    async def lock_spy(lesson_id: uuid.UUID) -> Lesson | None:
        order.append("lesson")
        return await lock(lesson_id)

    async def advance_spy(*args):  # type: ignore[no-untyped-def]
        order.append("job")
        return await advance(*args)

    world.lessons.lock, world.jobs.advance = lock_spy, advance_spy  # type: ignore[method-assign]
    await world.handler.handle(ProcessMediaCommand.for_job(job))

    assert order[:2] == ["lesson", "job"]


async def test_a_lesson_corrupted_during_preparation_does_not_block_a_cancel() -> None:
    world = World()
    world.handler = ProcessMediaHandler(
        world.transactions, CancelDuring(world), RecordingTranscriber(), write_retry_delays=(0, 0)
    )
    job = await world.pending_job()

    async def corrupt(lesson_id: uuid.UUID) -> Lesson | None:
        raise StoredLessonUnreadableError("bad row")

    world.lessons.lock = corrupt  # type: ignore[method-assign]
    result = await world.handler.handle(ProcessMediaCommand.for_job(job))

    assert result is not None and result.status is JobStatus.CANCELLED


# --- a state write fails after the claim (review of wave 3, point 1) ----------------


def flaky_advance(world: World, failures: int, *, commit_first: bool = False) -> list[int]:
    """Make jobs.advance raise `failures` times, like PostgreSQL restarting.

    With commit_first the change is written before the error: the commit went
    through but the answer was lost on the way back.
    """
    real = world.jobs.advance
    calls: list[int] = []

    async def advance(*args):  # type: ignore[no-untyped-def]
        calls.append(1)
        if len(calls) <= failures:
            if commit_first:
                await real(*args)
            raise ConnectionError("database restarting")
        return await real(*args)

    world.jobs.advance = advance  # type: ignore[method-assign]
    return calls


async def test_a_step_write_that_fails_once_is_retried_and_the_job_goes_on() -> None:
    world = World()
    job = await world.pending_job()
    flaky_advance(world, failures=1)

    result = await world.handler.handle(ProcessMediaCommand.for_job(job))

    assert result is not None and result.status is JobStatus.DONE


async def test_a_write_that_committed_before_the_error_is_not_lost() -> None:
    # The retry finds 0 rows (the job already moved on). Without re-reading, the
    # handler would drop the run and leave the job TRANSCRIBING with no worker.
    world = World()
    job = await world.pending_job()
    flaky_advance(world, failures=1, commit_first=True)

    result = await world.handler.handle(ProcessMediaCommand.for_job(job))

    assert result is not None and result.status is JobStatus.DONE
    assert (await world.stored(job)).version == job.version + 4


async def test_retrying_a_write_is_bounded() -> None:
    world = World()
    job = await world.pending_job()
    calls = flaky_advance(world, failures=99)

    with pytest.raises(ConnectionError):
        await world.handler.handle(ProcessMediaCommand.for_job(job))

    assert len(calls) == 3  # first try + the two delays


async def test_a_refused_transition_is_not_retried() -> None:
    # A bug, not an outage: retrying cannot help.
    world = World()
    job = await world.pending_job()
    calls: list[int] = []

    async def illegal(*args):  # type: ignore[no-untyped-def]
        calls.append(1)
        raise InvalidJobTransitionError("illegal")

    world.jobs.advance = illegal  # type: ignore[method-assign]
    with pytest.raises(InvalidJobTransitionError):
        await world.handler.handle(ProcessMediaCommand.for_job(job))

    assert len(calls) == 1


# --- review of wave 3, round 3 -----------------------------------------------------


async def test_a_failed_re_read_after_a_lost_commit_is_retried_too() -> None:
    # The advance to TRANSCRIBING commits but its answer is lost; the retry sees 0 rows;
    # the confirming re-read then hits a blip. Must not give up while tries remain.
    world = World()
    job = await world.pending_job()
    flaky_advance(world, failures=1, commit_first=True)
    real_find = world.jobs.find_by_id
    blips = [1]

    async def find_once_broken(*args):  # type: ignore[no-untyped-def]
        if blips:
            blips.pop()
            raise ConnectionError("blip on re-read")
        return await real_find(*args)

    world.jobs.find_by_id = find_once_broken  # type: ignore[method-assign]
    result = await world.handler.handle(ProcessMediaCommand.for_job(job))

    assert result is not None and result.status is JobStatus.DONE


@pytest.mark.parametrize(
    "error",
    [TranscriptionFailedError(), TranscriptionFailedError("   ")],
)
async def test_a_transcription_error_without_message_still_fails_the_job(error) -> None:  # type: ignore[no-untyped-def]
    world = World(transcriber=FailingTranscriber(error))
    job = await world.pending_job()

    result = await world.handler.handle(ProcessMediaCommand.for_job(job))

    assert result is not None
    assert (result.status, result.error_kind) == (JobStatus.FAILED, JobErrorKind.PERMANENT)
    assert result.error


async def test_a_preparation_error_without_message_still_fails_the_job() -> None:
    world = World(preparer=SpyMediaPreparer(error=MediaPreparationError("", permanent=True)))
    job = await world.pending_job()

    result = await world.handler.handle(ProcessMediaCommand.for_job(job))

    assert result is not None and result.status is JobStatus.FAILED
    assert result.error


async def test_a_job_row_that_cannot_be_read_drops_the_command() -> None:
    # Wave 2 (review PR #23): a corrupt row never heals, so the command must not go
    # back to the loop to be requeued forever. Any adapter signals it with
    # StoredJobUnreadableError; the handler returns None (drop), it does not raise.
    from contextlib import asynccontextmanager

    from app.application.handlers.process_media_handler import ProcessMediaHandler
    from app.application.ports.job_transactions import JobStore, JobTransactions
    from app.domain.repositories.job_repository import StoredJobUnreadableError
    from app.infrastructure.ai.fake_transcriber import FakeTranscriber
    from app.infrastructure.media.fake_media_preparer import FakeMediaPreparer
    from app.infrastructure.memory.in_memory_job_repository import InMemoryJobRepository
    from app.infrastructure.memory.in_memory_lesson_repository import InMemoryLessonRepository

    class UnreadableJobs(InMemoryJobRepository):
        async def claim(self, job_id, attempt):  # type: ignore[no-untyped-def]
            raise StoredJobUnreadableError("job row breaks a Job rule")

    class Transactions(JobTransactions):
        @asynccontextmanager
        async def _tx(self):  # type: ignore[no-untyped-def]
            yield JobStore(jobs=UnreadableJobs(), lessons=InMemoryLessonRepository())

        def begin(self):  # type: ignore[no-untyped-def]
            return self._tx()

    handler = ProcessMediaHandler(Transactions(), FakeMediaPreparer(), FakeTranscriber())
    command = ProcessMediaCommand(job_id=uuid.uuid4(), attempt=1)

    assert await handler.handle(command) is None


# --- no infrastructure detail reaches the user (review: error messages) -------------

SECRET = "redis://10.0.0.5:6379 password=hunter2 /srv/media/u1/a.mp3"


async def test_an_unexpected_error_is_stored_with_a_fixed_public_message(caplog) -> None:  # type: ignore[no-untyped-def]
    # job.error and lesson.error_message reach the API: a raw exception there leaks
    # hosts, paths and credentials. The detail belongs in the server log only.
    world = World(transcriber=FailingTranscriber(ConnectionError(SECRET)))
    job = await world.pending_job()

    result = await world.handler.handle(ProcessMediaCommand.for_job(job))

    lesson = await world.lessons.find_by_id(job.lesson_id)
    assert result is not None and lesson is not None
    assert result.error == UNEXPECTED_FAILURE_MESSAGE
    assert lesson.error_message == UNEXPECTED_FAILURE_MESSAGE
    assert "10.0.0.5" in caplog.text  # still there for whoever runs the server
    assert "hunter2" not in result.error


# --- wave 4: segmenting and saving the result ---------------------------------------


def captioned(*captions: TranscriptSegment, duration: float = 4.52) -> SpyMediaPreparer:
    return SpyMediaPreparer(PreparedMedia(AUDIO, duration, captions=captions))


HELLO = TranscriptSegment("Hello.", 0.0, 1.0)


async def test_captions_are_stored_as_sentences_and_the_lesson_is_ready() -> None:
    world = World(preparer=captioned(HELLO, TranscriptSegment("Bye.", 1.0, 5.0)))
    job = await world.pending_job()

    await world.handler.handle(ProcessMediaCommand.for_job(job))

    lesson = await world.lessons.find_by_id(job.lesson_id)
    assert lesson is not None
    assert lesson.sentences == [Sentence(0, "Hello.", 0, 1), Sentence(1, "Bye.", 1, 4.52)]
    assert (lesson.status, lesson.duration_seconds) == (LessonStatus.READY, 4.52)
    assert lesson.error_message is None


async def test_repeated_warnings_are_logged_once_with_their_count(caplog) -> None:  # type: ignore[no-untyped-def]
    # Second review of PR #52: a thousand bad cues were a thousand identical lines.
    broken = tuple(TranscriptSegment("x.", 20.0 + i, 21.0 + i) for i in range(50))
    world = World(preparer=captioned(HELLO, *broken))
    job = await world.pending_job()

    await world.handler.handle(ProcessMediaCommand.for_job(job))

    (line,) = [m for m in caplog.messages if "unusable times" in m]
    assert str(job.id) in line and "x50" in line


async def test_a_transcript_is_stored_through_the_same_pipeline() -> None:
    world = World(transcriber=RecordingTranscriber())
    job = await world.pending_job()

    await world.handler.handle(ProcessMediaCommand.for_job(job))

    lesson = await world.lessons.find_by_id(job.lesson_id)
    assert lesson is not None
    assert lesson.sentences == [Sentence(0, "Hi.", 0, 1)]
    assert (lesson.status, lesson.duration_seconds) == (LessonStatus.READY, 8.0)


async def test_processing_again_replaces_the_old_sentences() -> None:
    world = World(preparer=captioned(HELLO))
    job = await world.pending_job()
    await world.lessons.replace_sentences(
        job.lesson_id, [Sentence(0, "Old.", 0, 1), Sentence(1, "Older.", 1, 2)]
    )

    await world.handler.handle(ProcessMediaCommand.for_job(job))

    lesson = await world.lessons.find_by_id(job.lesson_id)
    assert lesson is not None and lesson.sentences == [Sentence(0, "Hello.", 0, 1)]


async def test_no_usable_sentence_fails_the_job_permanently() -> None:
    world = World(preparer=captioned(TranscriptSegment("[music]", 0, 1)))
    job = await world.pending_job()

    result = await world.handler.handle(ProcessMediaCommand.for_job(job))

    lesson = await world.lessons.find_by_id(job.lesson_id)
    assert result is not None and lesson is not None
    assert (result.status, result.error_kind, result.error) == (
        JobStatus.FAILED,
        JobErrorKind.PERMANENT,
        NO_SENTENCE_MESSAGE,
    )
    assert (lesson.status, lesson.sentences) == (LessonStatus.FAILED, [])


class HookStep(PipelineHandler):
    """Runs `action` in the middle of segmenting, then yields one sentence."""

    def __init__(self, action) -> None:  # type: ignore[no-untyped-def]
        super().__init__()
        self.action = action

    def process(self, context: PipelineContext) -> None:
        self.action()
        context.sentences = [Sentence(0, "Hello.", 0, 1)]


def with_pipeline(world: World, action) -> None:  # type: ignore[no-untyped-def]
    world.handler = ProcessMediaHandler(
        world.transactions,
        world.preparer,
        world.transcriber,
        pipeline=HookStep(action),
        write_retry_delays=(0, 0),
    )


async def test_a_bug_in_the_pipeline_is_permanent_and_its_detail_stays_in_the_log(caplog) -> None:  # type: ignore[no-untyped-def]
    world = World(preparer=captioned(HELLO))

    def crash() -> None:
        raise ValueError(SECRET)

    with_pipeline(world, crash)
    job = await world.pending_job()

    result = await world.handler.handle(ProcessMediaCommand.for_job(job))

    assert result is not None
    assert (result.error_kind, result.error) == (JobErrorKind.PERMANENT, SEGMENTING_FAILED_MESSAGE)
    assert "10.0.0.5" in caplog.text


async def test_the_pipeline_runs_outside_any_transaction() -> None:
    world = World(preparer=captioned(HELLO))
    seen: list[int] = []
    with_pipeline(world, lambda: seen.append(world.transactions.open))

    await world.handler.handle(ProcessMediaCommand.for_job(await world.pending_job()))

    assert seen == [0]


async def test_a_cancel_during_segmenting_drops_the_result() -> None:
    world = World(preparer=captioned(HELLO))
    job = await world.pending_job()
    with_pipeline(world, lambda: world.jobs._jobs[job.id].cancel())

    result = await world.handler.handle(ProcessMediaCommand.for_job(job))

    lesson = await world.lessons.find_by_id(job.lesson_id)
    assert result is not None and result.status is JobStatus.CANCELLED
    assert lesson is not None
    assert (lesson.status, lesson.error_message, lesson.sentences) == (
        LessonStatus.FAILED,
        CANCELLED_MESSAGE,
        [],
    )


async def test_a_lesson_and_its_job_deleted_during_segmenting_end_the_run_quietly() -> None:
    world = World(preparer=captioned(HELLO))
    job = await world.pending_job()

    def delete() -> None:  # what ON DELETE CASCADE does
        world.lessons._lessons.clear()
        world.jobs._jobs.clear()

    with_pipeline(world, delete)

    assert await world.handler.handle(ProcessMediaCommand.for_job(job)) is None


async def test_a_lesson_corrupted_before_the_save_fails_the_job_permanently() -> None:
    world = World(preparer=captioned(HELLO))
    job = await world.pending_job()
    lessons = LessonCorruptedAfterClaim()
    lessons._lessons = world.lessons._lessons
    world.transactions = InMemoryJobTransactions(world.jobs, lessons)
    with_pipeline(world, lambda: None)

    result = await world.handler.handle(ProcessMediaCommand.for_job(job))

    assert result is not None
    assert (result.status, result.error_kind, result.error) == (
        JobStatus.FAILED,
        JobErrorKind.PERMANENT,
        UNREADABLE_LESSON_MESSAGE,
    )


async def test_the_lesson_is_locked_before_the_job_when_completing() -> None:
    world = World(preparer=captioned(HELLO))
    job = await world.pending_job()
    order: list[str] = []
    lock, complete = world.lessons.lock, world.jobs.complete

    async def lock_spy(*args):  # type: ignore[no-untyped-def]
        order.append("lesson")
        return await lock(*args)

    async def complete_spy(*args):  # type: ignore[no-untyped-def]
        order.append("job")
        return await complete(*args)

    world.lessons.lock, world.jobs.complete = lock_spy, complete_spy  # type: ignore[method-assign]
    await world.handler.handle(ProcessMediaCommand.for_job(job))

    # The first "lesson" is the checkpoint before SEGMENTING; the last pair is the save.
    assert order == ["lesson", "lesson", "job"]


async def test_only_one_transaction_saves_the_result() -> None:
    world = World(preparer=captioned(HELLO))

    await world.handler.handle(ProcessMediaCommand.for_job(await world.pending_job()))

    assert world.transactions.begun == 3  # claim, advance, complete + lesson


# --- every failure leaves a log line naming the job (review PR #39, round 4) --------


def failure_lines(caplog, job) -> list[str]:  # type: ignore[no-untyped-def]
    return [m for m in caplog.messages if str(job.id) in m and "cannot continue" in m]


async def test_a_media_failure_is_logged_with_its_job(caplog) -> None:  # type: ignore[no-untyped-def]
    error = MediaPreparationError("Impossible media duration", permanent=True)
    world = World(preparer=SpyMediaPreparer(error=error))
    job = await world.pending_job()

    await world.handler.handle(ProcessMediaCommand.for_job(job))

    (line,) = failure_lines(caplog, job)
    assert "downloading" in line.lower()
    assert "permanent" in line.lower()
    assert "Impossible media duration" in line


async def test_a_transcription_failure_is_logged_with_its_job(caplog) -> None:  # type: ignore[no-untyped-def]
    world = World(transcriber=FailingTranscriber(TranscriptionFailedError("No speech")))
    job = await world.pending_job()

    await world.handler.handle(ProcessMediaCommand.for_job(job))

    (line,) = failure_lines(caplog, job)
    assert "transcribing" in line.lower()
    assert "No speech" in line


async def test_an_unexpected_failure_is_logged_once_with_its_traceback(caplog) -> None:  # type: ignore[no-untyped-def]
    error = ConnectionError("boom")
    world = World(transcriber=FailingTranscriber(error))
    job = await world.pending_job()

    await world.handler.handle(ProcessMediaCommand.for_job(job))

    (record,) = [r for r in caplog.records if str(job.id) in r.getMessage()]
    assert record.exc_info is not None
    assert record.exc_info[1] is error
    assert "cannot continue" in record.getMessage()


# --- the same log rule for the wave 4 failures --------------------------------------


async def test_a_pipeline_bug_is_logged_once_with_its_traceback(caplog) -> None:  # type: ignore[no-untyped-def]
    world = World(preparer=captioned(HELLO))
    error = ValueError("boom")

    def crash() -> None:
        raise error

    with_pipeline(world, crash)
    job = await world.pending_job()

    await world.handler.handle(ProcessMediaCommand.for_job(job))

    (record,) = [r for r in caplog.records if str(job.id) in r.getMessage()]
    assert record.exc_info is not None and record.exc_info[1] is error
    assert "cannot continue" in record.getMessage()


async def test_a_lesson_missing_at_the_save_is_logged_with_its_job(caplog) -> None:  # type: ignore[no-untyped-def]
    world = World(preparer=captioned(HELLO))
    job = await world.pending_job()
    with_pipeline(world, lambda: world.lessons._lessons.clear())

    result = await world.handler.handle(ProcessMediaCommand.for_job(job))

    assert result is not None and result.status is JobStatus.FAILED
    (line,) = failure_lines(caplog, job)
    assert "segmenting" in line.lower()


# --- cancel during a long transcription, and how often progress is written -------


class EndlessTranscriber(TranscriberPort):
    """Never returns on its own: only a cancelled task ends it."""

    fingerprint = "test:v1"

    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.stopped = False

    async def transcribe(self, media, options=None, on_progress=None) -> TranscriptionResult:
        self.started.set()
        try:
            await asyncio.Event().wait()
        finally:
            self.stopped = True
        raise AssertionError("unreachable")


async def start_endless() -> tuple[World, EndlessTranscriber, Job, asyncio.Task]:
    transcriber = EndlessTranscriber()
    world = World(transcriber=transcriber)
    world.handler = ProcessMediaHandler(
        world.transactions, world.preparer, transcriber, cancel_poll_seconds=0.01
    )
    job = await world.pending_job()
    task = asyncio.create_task(world.handler.handle(ProcessMediaCommand.for_job(job)))
    await asyncio.wait_for(transcriber.started.wait(), 2)
    return world, transcriber, job, task


async def test_a_cancel_stops_a_running_transcription() -> None:
    world, transcriber, job, task = await start_endless()

    await world.jobs.cancel(job.id)
    result = await asyncio.wait_for(task, 2)

    assert result is not None and result.status is JobStatus.CANCELLED
    assert transcriber.stopped
    lesson = await world.lessons.find_by_id(job.lesson_id)
    assert (lesson.status, lesson.error_message) == (LessonStatus.FAILED, CANCELLED_MESSAGE)


async def test_a_job_taken_away_stops_its_transcription() -> None:
    world, transcriber, job, task = await start_endless()

    await world.jobs.delete(job.id)

    assert await asyncio.wait_for(task, 2) is None
    assert transcriber.stopped


async def test_stopping_the_handler_stops_the_transcription_too() -> None:
    _, transcriber, _, task = await start_endless()

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert transcriber.stopped


async def test_a_transcription_stopped_by_mistake_does_not_strand_the_job() -> None:
    # The job's rules make this unreachable: whatever stops a transcription also makes
    # the next checkpoint refuse. Should that ever break, fail now, not in an hour.
    transcriber = EndlessTranscriber()
    world = World(transcriber=transcriber)

    class Mistaken(ProcessMediaHandler):
        async def _no_longer_wanted(self, job: Job) -> bool:
            return True

    handler = Mistaken(world.transactions, world.preparer, transcriber, cancel_poll_seconds=0.01)
    job = await world.pending_job()

    result = await asyncio.wait_for(handler.handle(ProcessMediaCommand.for_job(job)), 2)

    assert result is not None
    assert (result.status, result.error_kind) == (JobStatus.FAILED, JobErrorKind.TRANSIENT)
    lesson = await world.lessons.find_by_id(job.lesson_id)
    assert lesson.status is LessonStatus.FAILED
