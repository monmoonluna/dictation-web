"""ProcessMediaHandler: the receiver of `ProcessMediaCommand`.

Command pattern, receiver side. The worker takes a command off the queue and
hands it here. The handler is a thin coordinator: the rules of *when* a job may
move live in `Job` (State pattern), *how* a step is stored lives in the
repository, and the slow work sits behind ports (`MediaPreparer`,
`TranscriberPort`), so the handler can be tested with fakes.

Flow:
    claim (PENDING -> DOWNLOADING)
    prepare media                       outside any transaction
    -> SEGMENTING if timed captions, else TRANSCRIBING
    transcribe                          outside any transaction
    -> SEGMENTING
    segmenting pipeline                 outside any transaction
    -> DONE + Lesson READY + sentences  one transaction, Lesson locked before Job

Every state change is its own short transaction (`JobTransactions`). Each
`advance` is also a checkpoint: a requested cancel is confirmed there, and the
handler stops when the job did not reach the step it asked for. A step that
finds no matching row (job deleted, cancelled, old attempt) returns None: this
run is no longer valid, so the handler drops it quietly.
"""

import asyncio
import contextlib
import logging
import time
from collections import Counter
from collections.abc import Awaitable, Callable, Iterable

from app.application.commands.process_media import ProcessMediaCommand
from app.application.pipeline import build_segmenting_pipeline
from app.application.pipeline.context import PipelineContext
from app.application.pipeline.handler import PipelineHandler
from app.application.ports.job_progress import JobProgress, JobProgressStore
from app.application.ports.job_transactions import (
    JobStore,
    JobTransactions,
    StoredLessonUnreadableError,
)
from app.application.ports.media_preparer import MediaPreparer
from app.application.use_cases.job_messages import CANCELLED_MESSAGE, UNREADABLE_LESSON_MESSAGE
from app.application.use_cases.watch_job import PERCENT_BY_STATUS
from app.domain.entities.job import Job
from app.domain.entities.lesson import Lesson
from app.domain.entities.sentence import Sentence
from app.domain.exceptions import DomainError, MediaPreparationError, TranscriptionFailedError
from app.domain.ports.media_source import MediaFile
from app.domain.ports.transcriber import (
    TranscriberPort,
    TranscriptionOptions,
    TranscriptionProgress,
    TranscriptionResult,
    TranscriptSegment,
)
from app.domain.repositories.job_repository import StoredJobUnreadableError
from app.domain.value_objects.job_error_kind import JobErrorKind
from app.domain.value_objects.job_status import JobStatus

logger = logging.getLogger(__name__)

# How often a running transcription looks for a cancel request.
CANCEL_POLL_SECONDS = 2.0
# Segment reports closer than this are skipped unless the percent moved: the progress
# stream reads once a second, so more writes would not be seen.
REPORT_INTERVAL_SECONDS = 1.0

# What the user sees (job.error, lesson.error_message, both returned by the API)
# when something unexpected breaks: never the raw exception, which can carry
# hosts, paths or credentials. The detail goes to the server log.
UNEXPECTED_FAILURE_MESSAGE = "Processing failed because of a temporary server problem"
MISSING_LESSON_MESSAGE = "The lesson no longer exists"
NO_SENTENCE_MESSAGE = "No usable sentence was found"
SEGMENTING_FAILED_MESSAGE = "The transcript could not be split into sentences"


def _reason(error: Exception, default: str) -> str:
    """The error's message, or `default`: Job refuses an empty failure reason, and a
    refused write after the claim would leave the job stuck in a running state."""
    return str(error).strip() or default


class ProcessMediaHandler:
    def __init__(
        self,
        transactions: JobTransactions,
        preparer: MediaPreparer,
        transcriber: TranscriberPort,
        *,
        pipeline: PipelineHandler | None = None,
        progress: JobProgressStore | None = None,
        write_retry_delays: tuple[float, ...] = (0.5, 2.0),
        cancel_poll_seconds: float = CANCEL_POLL_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._cancel_poll_seconds = cancel_poll_seconds
        self._clock = clock
        self._write_retry_delays = write_retry_delays
        self._transactions = transactions
        self._progress = progress
        self._preparer = preparer
        self._transcriber = transcriber
        self._pipeline = pipeline or build_segmenting_pipeline()

    async def handle(self, command: ProcessMediaCommand) -> Job | None:
        """Return the job as this run left it, or None when the command must be ignored."""
        try:
            async with self._transactions.begin() as store:
                job = await store.jobs.claim(command.job_id, command.attempt)
                if job is None:
                    return None
                try:
                    lesson = await store.lessons.find_by_id(job.lesson_id)
                except StoredLessonUnreadableError:
                    # Same reason as below: the row never heals, so raising would make
                    # the loop put the command back forever. Fail the job in the claim's
                    # own transaction; the lesson cannot be read, so it is left as is.
                    logger.error("job %s: its lesson row is corrupt", job.id)
                    return await store.jobs.fail_running(
                        job.id,
                        job.attempt,
                        job.status,
                        UNREADABLE_LESSON_MESSAGE,
                        JobErrorKind.PERMANENT,
                    )
        except StoredJobUnreadableError:
            # A corrupt row never heals: raising would make the loop put the command
            # back forever. Drop it, with one clear error for a human to act on.
            logger.error("dropping the command for job %s: its row is corrupt", command.job_id)
            return None
        if lesson is None:
            return await self._fail(job, MISSING_LESSON_MESSAGE, JobErrorKind.PERMANENT)

        try:
            prepared = await self._preparer.prepare(lesson)
        except MediaPreparationError as error:
            kind = JobErrorKind.PERMANENT if error.permanent else JobErrorKind.TRANSIENT
            return await self._fail(job, _reason(error, "The media could not be prepared"), kind)
        except Exception as error:  # noqa: BLE001  any other provider error may pass
            return await self._fail_unexpected(job, error)

        if prepared.has_timed_captions:
            # Captions already carry the timing: no transcription needed.
            job = await self._advance(job, JobStatus.SEGMENTING)
            return await self._segment(job, prepared.captions or (), prepared.duration_seconds)

        job = await self._advance(job, JobStatus.TRANSCRIBING)
        if job is None or job.status is not JobStatus.TRANSCRIBING:
            return job  # gone, or cancelled at this checkpoint
        try:
            transcript = await self._transcribe_while_wanted(prepared.audio, lesson, job)
        except TranscriptionFailedError as error:
            reason = _reason(error, "The audio could not be transcribed")
            return await self._fail(job, reason, JobErrorKind.PERMANENT)
        except Exception as error:  # noqa: BLE001
            return await self._fail_unexpected(job, error)
        # After a stopped transcription this checkpoint confirms the cancel, or finds
        # nothing to move because the job is gone.
        job = await self._advance(job, JobStatus.SEGMENTING)
        if transcript is None:
            if job is not None and job.status is JobStatus.SEGMENTING:
                # Not reachable by the Job's rules. If it ever is, nobody would finish
                # this job before the sweeper, so fail it now for the user to retry.
                logger.error("job %s: transcription stopped but the job moved on", job.id)
                return await self._fail(job, UNEXPECTED_FAILURE_MESSAGE, JobErrorKind.TRANSIENT)
            return job
        return await self._segment(job, transcript.segments, prepared.duration_seconds)

    async def _transcribe_while_wanted(
        self, audio: MediaFile, lesson: Lesson, job: Job
    ) -> TranscriptionResult | None:
        """Transcribe, looking at the job every few seconds; None when it was stopped
        because the result is no longer wanted (cancel requested, job gone or taken over)."""
        task = asyncio.create_task(self._transcribe(audio, lesson, job))
        try:
            while True:
                done, _ = await asyncio.wait({task}, timeout=self._cancel_poll_seconds)
                if done:
                    return task.result()
                if await self._no_longer_wanted(job):
                    logger.info("job %s: stopping its transcription", job.id)
                    return None
        finally:
            # Also when the handler itself is cancelled (worker shutdown).
            if not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task

    async def _no_longer_wanted(self, job: Job) -> bool:
        try:
            async with self._transactions.begin() as store:
                current = await store.jobs.find_by_id(job.id)
        except Exception:
            # Unknown is not "stop": the next checkpoint still guards the result.
            logger.warning("job %s: could not check for a cancel", job.id, exc_info=True)
            return False
        return (
            current is None
            or current.cancel_requested
            or (current.attempt, current.status) != (job.attempt, job.status)
        )

    async def _segment(
        self, job: Job | None, segments: Iterable[TranscriptSegment], duration_seconds: float
    ) -> Job | None:
        """Both paths, transcript and captions, meet here."""
        if job is None or job.status is not JobStatus.SEGMENTING:
            return job  # gone, or cancelled at this checkpoint
        try:
            context = PipelineContext.from_segments(segments, duration_seconds)
            self._pipeline.handle(context)
        except Exception as error:  # noqa: BLE001
            # Plain computation: the same input fails the same way, so no retry.
            return await self._fail(
                job, SEGMENTING_FAILED_MESSAGE, JobErrorKind.PERMANENT, unexpected=error
            )
        # One line per kind: a long file with bad times would write thousands.
        for warning, count in Counter(context.warnings).items():
            logger.warning("job %s: %s (x%d)", job.id, warning, count)
        if not context.sentences:
            return await self._fail(job, NO_SENTENCE_MESSAGE, JobErrorKind.PERMANENT)
        await self._report(job, 90)
        done = await self._complete(job, context.sentences, duration_seconds)
        if done is not None and done.status is JobStatus.DONE:
            await self._report(done, 100)  # only once committed
        return done

    async def _complete(
        self, job: Job, sentences: list[Sentence], duration_seconds: float
    ) -> Job | None:
        async def write() -> Job | None:
            async with self._transactions.begin() as store:
                # Lesson first, then Job: same order, same reason as in `_fail`.
                try:
                    lesson = await store.lessons.lock(job.lesson_id)
                except StoredLessonUnreadableError:
                    logger.error("job %s: its lesson row is corrupt", job.id)
                    return await store.jobs.fail_running(
                        job.id,
                        job.attempt,
                        job.status,
                        UNREADABLE_LESSON_MESSAGE,
                        JobErrorKind.PERMANENT,
                    )
                if lesson is None:
                    # In SQL the job went with it (CASCADE): 0 rows, nothing to log.
                    failed = await store.jobs.fail_running(
                        job.id,
                        job.attempt,
                        job.status,
                        MISSING_LESSON_MESSAGE,
                        JobErrorKind.PERMANENT,
                    )
                    if failed is not None:
                        self._log_failure(job, MISSING_LESSON_MESSAGE, JobErrorKind.PERMANENT)
                    return failed
                done = await store.jobs.complete(job.id, job.attempt)
                if done is None or done.status is not JobStatus.DONE:
                    await self._release_if_cancelled(store, lesson, done)
                    return done  # gone, or cancelled: drop the result
                lesson.attach_sentences(sentences, duration_seconds)  # A's rules decide READY
                await store.lessons.replace_sentences(lesson.id, lesson.sentences)
                await store.lessons.update(
                    lesson.id,
                    {
                        "status": lesson.status,
                        "duration_seconds": lesson.duration_seconds,
                        "error_message": lesson.error_message,
                    },
                )
                return done

        return await self._write_with_retries(job, write)

    async def _transcribe(self, audio: MediaFile, lesson: Lesson, job: Job) -> TranscriptionResult:
        options = TranscriptionOptions(language=lesson.language, with_timestamps=True)
        last_percent = 10

        written_percent, written_at = last_percent, float("-inf")

        async def on_progress(progress: TranscriptionProgress) -> None:
            nonlocal last_percent, written_percent, written_at
            # 70 belongs to the committed SEGMENTING state, even when Whisper
            # has yielded its last segment but has not returned yet.
            last_percent = max(last_percent, min(69, 10 + max(1, int(60 * progress.fraction))))
            now = self._clock()
            if last_percent == written_percent and now - written_at < REPORT_INTERVAL_SECONDS:
                return
            written_percent, written_at = last_percent, now
            await self._report(job, last_percent, f"Transcribing segment {progress.segments_done}")

        return await self._transcriber.transcribe(audio, options, on_progress=on_progress)

    async def _advance(self, job: Job, target: JobStatus) -> Job | None:
        async def write() -> Job | None:
            async with self._transactions.begin() as store:
                # Lesson first: this checkpoint may confirm a cancel, which writes both.
                try:
                    lesson = await store.lessons.lock(job.lesson_id)
                except StoredLessonUnreadableError:
                    lesson = None  # the later steps report it; a cancel must still work
                moved = await store.jobs.advance(job.id, job.attempt, job.status, target)
                await self._release_if_cancelled(store, lesson, moved)
                return moved

        moved = await self._write_with_retries(job, write)
        if moved is not None and moved.status is target:
            await self._report(moved, PERCENT_BY_STATUS[target])
        return moved

    async def _report(self, job: Job, percent: int, message: str | None = None) -> None:
        """Best effort, outside any transaction: progress must never fail a job."""
        if self._progress is None:
            return
        try:
            record = JobProgress(job.attempt, job.status, percent, message)
            await self._progress.save(job.id, record)
        except Exception:
            logger.warning("job %s: could not report progress", job.id, exc_info=True)

    async def _fail(
        self,
        job: Job,
        reason: str,
        kind: JobErrorKind,
        *,
        unexpected: Exception | None = None,
    ) -> Job | None:
        # The one log line of every failure after the claim: lower layers (value
        # objects, adapters) do not know the job. Before the write, so it is there even
        # if the database is down. Not "failed": a requested cancel can still win.
        self._log_failure(job, reason, kind, unexpected)

        async def write() -> Job | None:
            async with self._transactions.begin() as store:
                # Lesson first, then Job: the order SubmitMediaJob and ON DELETE CASCADE
                # use, so a lesson deleted at the same moment cannot deadlock with us.
                failure, failure_kind = reason, kind
                try:
                    lesson = await store.lessons.lock(job.lesson_id)
                except StoredLessonUnreadableError:
                    # The row became unreadable after the claim. Raising here would leave
                    # the job stuck running (a redelivered claim finds 0 rows), so record
                    # the job's failure and leave the unreadable lesson as it is. The row
                    # lock is taken by the query before mapping fails, so the order
                    # Lesson -> Job still holds.
                    logger.error("job %s: its lesson row is corrupt", job.id)
                    lesson = None
                    # A retry would meet the same corrupt row, whatever failed first.
                    failure, failure_kind = UNREADABLE_LESSON_MESSAGE, JobErrorKind.PERMANENT
                failed = await store.jobs.fail_running(
                    job.id, job.attempt, job.status, failure, failure_kind
                )
                if failed is not None and failed.status is JobStatus.FAILED and lesson:
                    # Design: "Khi lỗi, gọi Lesson.mark_failed()". Without it the lesson
                    # stays PROCESSING and SubmitMediaJob refuses to resubmit it.
                    lesson.mark_failed(reason)
                    await store.lessons.update(
                        lesson.id, {"status": lesson.status, "error_message": reason}
                    )
                await self._release_if_cancelled(store, lesson, failed)
                return failed

        return await self._write_with_retries(job, write)

    @staticmethod
    async def _release_if_cancelled(
        store: JobStore, lesson: Lesson | None, job: Job | None
    ) -> None:
        """A confirmed cancel takes the lesson out of PROCESSING, in the same transaction.
        Provisional (A and E): the lesson has no CANCELLED status."""
        if lesson is None or job is None or job.status is not JobStatus.CANCELLED:
            return
        lesson.mark_failed(CANCELLED_MESSAGE)
        await store.lessons.update(
            lesson.id, {"status": lesson.status, "error_message": lesson.error_message}
        )

    async def _write_with_retries(
        self, job: Job, write: Callable[[], Awaitable[Job | None]]
    ) -> Job | None:
        """Run one state write, retrying a failed transaction a few times.

        After the claim, a lost write cannot be redone by redelivering the command:
        `claim` only takes PENDING jobs, so the job would stay stuck in a running
        state. A short database outage is therefore retried here. A longer one still
        raises (the loop puts the command back) and is left to the wave-5 sweeper.

        A commit can succeed and its answer still be lost. The retry then matches
        0 rows; re-reading tells "already done by us" (same attempt, moved off the
        step we started from) apart from "really gone or taken over".
        """
        retried = False
        for delay in (*self._write_retry_delays, None):
            try:
                result = await write()
                if result is None and retried:
                    # Inside the try: a blip on this confirming read is retried like
                    # the write itself, instead of leaving the job stuck mid-step.
                    result = await self._already_written(job)
                return result
            except DomainError:
                raise  # a refused transition is a bug, not an outage
            except Exception:
                if delay is None:
                    raise
                logger.warning("state write for job %s failed; retrying", job.id, exc_info=True)
                retried = True
                await asyncio.sleep(delay)
        raise AssertionError("unreachable")  # pragma: no cover

    async def _already_written(self, job: Job) -> Job | None:
        async with self._transactions.begin() as store:
            current = await store.jobs.find_by_id(job.id)
        if (
            current is not None
            and current.attempt == job.attempt
            and current.status is not job.status
        ):
            return current
        return None

    @staticmethod
    def _log_failure(
        job: Job, reason: str, kind: JobErrorKind, unexpected: Exception | None = None
    ) -> None:
        logger.warning(
            "job %s (attempt %d) cannot continue at %s: %r (%s)",
            job.id,
            job.attempt,
            job.status.value,
            reason,
            kind.value,
            exc_info=unexpected,
        )

    async def _fail_unexpected(self, job: Job, error: Exception) -> Job | None:
        # Network, timeouts, a crashed model server: worth one more try.
        # The stored reason is fixed text, so the traceback goes to the log.
        return await self._fail(
            job, UNEXPECTED_FAILURE_MESSAGE, JobErrorKind.TRANSIENT, unexpected=error
        )
