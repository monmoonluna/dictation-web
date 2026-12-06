"""SweepJobs: one pass over the jobs nobody is working on any more.

1. PENDING for too long: its command was probably lost (a crash between commit and
   publish). Send it again. A duplicate is harmless: `claim` takes a PENDING job of that
   attempt once.
2. In a running step for too long, and no progress report of this attempt and step within
   that time: its worker probably died (or the answer to its claim's commit was lost).
   Fail it TRANSIENT, so the user can retry. `attempt` is the fencing
   token: a worker that was only slow then matches 0 rows, so it cannot overwrite a retry.
   The price: a live step slower than `stuck_after` that reports nothing (or while the
   progress store is down) loses its result.
"""

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import UUID

from app.application.commands.process_media import ProcessMediaCommand
from app.application.ports.command_queue import CommandQueue
from app.application.ports.job_progress import JobProgressStore
from app.application.ports.job_transactions import JobTransactions, StoredLessonUnreadableError
from app.application.use_cases.job_messages import (
    CANCELLED_MESSAGE,
    STUCK_MESSAGE,
    UNREADABLE_LESSON_MESSAGE,
)
from app.domain.exceptions import InvalidJobError, QueueUnavailableError
from app.domain.repositories.job_repository import CLAIMED_STATUSES, StaleJob
from app.domain.value_objects.job_error_kind import JobErrorKind
from app.domain.value_objects.job_status import JobStatus
from app.domain.value_objects.lesson_status import LessonStatus

logger = logging.getLogger(__name__)

PENDING_AFTER = timedelta(minutes=5)
STUCK_AFTER = timedelta(minutes=60)


class SweepJobs:
    def __init__(
        self,
        transactions: JobTransactions,
        queue: CommandQueue,
        *,
        pending_after: timedelta = PENDING_AFTER,
        stuck_after: timedelta = STUCK_AFTER,
        batch: int = 100,
        progress: JobProgressStore | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._transactions = transactions
        self._queue = queue
        self._pending_after = pending_after
        self._stuck_after = stuck_after
        self._batch = batch
        self._progress = progress
        self._now = now
        # Where the last pass stopped, so a full batch cannot hide the jobs behind it.
        self._after: dict[frozenset[JobStatus], UUID | None] = {}
        self._before: dict[frozenset[JobStatus], UUID | None] = {}  # where this pass began

    async def execute(self) -> None:
        pending = frozenset({JobStatus.PENDING})
        found = await self._page(pending, self._pending_after)
        for sent, stale in enumerate(found):
            try:
                await self._queue.publish(ProcessMediaCommand(stale.job_id, stale.attempt))
            except QueueUnavailableError:
                logger.warning("queue unavailable: job %s stays for a later pass", stale.job_id)
                # Start the next pass at this job, not after the whole batch.
                self._after[pending] = found[sent - 1].job_id if sent else self._before[pending]
                break
            except InvalidJobError:
                logger.error("job %s: its row is corrupt", stale.job_id)
                continue
            logger.info("queued job %s (attempt %d) again", stale.job_id, stale.attempt)
        for stale in await self._page(CLAIMED_STATUSES, self._stuck_after):
            try:
                if not await self._still_reporting(stale):
                    await self._fail(stale)
            except Exception:
                # One bad row must not keep every other job stuck.
                logger.exception("could not settle stuck job %s", stale.job_id)

    async def _still_reporting(self, stale: StaleJob) -> bool:
        """The status has not changed for long, but the worker may still be reporting
        progress inside it (a long transcription). Without a record: not alive."""
        if self._progress is None:
            return False
        record = await self._progress.load(stale.job_id)
        if record is None or record.reported_at is None:
            return False
        same_step = (record.attempt, record.status) == (stale.attempt, stale.status)
        return same_step and self._now() - record.reported_at < self._stuck_after

    async def _page(self, statuses: frozenset[JobStatus], age: timedelta) -> list[StaleJob]:
        self._before[statuses] = self._after.get(statuses)
        async with self._transactions.begin() as store:
            found = await store.jobs.find_stale(
                statuses, self._now() - age, self._batch, self._before[statuses]
            )
        # A short page was the last one: start over next time.
        self._after[statuses] = found[-1].job_id if len(found) == self._batch else None
        return found

    async def _fail(self, stale: StaleJob) -> None:
        async with self._transactions.begin() as store:
            # Lesson first, then Job, like every other writer.
            reason, kind = STUCK_MESSAGE, JobErrorKind.TRANSIENT
            try:
                lesson = await store.lessons.lock(stale.lesson_id)
            except StoredLessonUnreadableError:
                lesson = None
                reason, kind = UNREADABLE_LESSON_MESSAGE, JobErrorKind.PERMANENT
            job = await store.jobs.fail_running(
                stale.job_id, stale.attempt, stale.status, reason, kind
            )
            if job is None:
                return  # it moved on since it was listed
            if lesson is not None and lesson.status is LessonStatus.PROCESSING:
                cancelled = job.status is JobStatus.CANCELLED
                lesson.mark_failed(CANCELLED_MESSAGE if cancelled else reason)
                await store.lessons.update(
                    lesson.id, {"status": lesson.status, "error_message": lesson.error_message}
                )
        logger.warning(
            "job %s (attempt %d) was stuck at %s: now %s",
            stale.job_id,
            stale.attempt,
            stale.status.value,
            job.status.value,
        )
