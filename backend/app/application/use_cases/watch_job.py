"""WatchJob: the events a progress stream sends for one job.

Each tick reads the job from the database (short transaction), then its progress, and
yields an event only when something changed. The first event of a connection is the
snapshot, so reconnecting needs no history. Nothing is held while waiting.
"""

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from uuid import UUID

from app.application.ports.job_progress import JobProgress, JobProgressStore
from app.application.ports.job_transactions import JobTransactions
from app.domain.entities.job import Job
from app.domain.exceptions import JobNotFoundError
from app.domain.value_objects.job_status import JobStatus

logger = logging.getLogger(__name__)

PERCENT_BY_STATUS = {
    JobStatus.PENDING: 0,
    JobStatus.DOWNLOADING: 0,
    JobStatus.TRANSCRIBING: 10,
    JobStatus.SEGMENTING: 70,
    JobStatus.DONE: 100,
}
MESSAGE_BY_STATUS = {
    JobStatus.PENDING: "Waiting to start",
    JobStatus.DOWNLOADING: "Preparing the media",
    JobStatus.TRANSCRIBING: "Transcribing",
    JobStatus.SEGMENTING: "Splitting into sentences",
}
# FAILED ends a stream too: a retry is watched on a new connection.
_STREAM_ENDS = frozenset({JobStatus.DONE, JobStatus.FAILED, JobStatus.CANCELLED})


def progress_of(job: Job, record: JobProgress | None) -> tuple[int, str | None]:
    """(percent, detailed message) of the job. A record from another attempt or stage
    is stale; FAILED and CANCELLED keep the percent the run reached, not its message."""
    if record is not None and record.attempt == job.attempt:
        if record.status is job.status:
            return record.percent, record.message
        if job.status in (JobStatus.FAILED, JobStatus.CANCELLED):
            return record.percent, None
    return PERCENT_BY_STATUS.get(job.status, 0), None


@dataclass(frozen=True)
class JobSnapshot:
    job: Job
    percent: int
    detail: str | None = None  # from the progress store, e.g. "Transcribing segment 12/28"

    @property
    def message(self) -> str | None:
        if self.job.cancel_requested and self.job.status is not JobStatus.CANCELLED:
            return "Cancelling"
        return self.detail or MESSAGE_BY_STATUS.get(self.job.status)


@dataclass(frozen=True)
class JobEvent(JobSnapshot):
    seq: int = field(kw_only=True)


class WatchJob:
    def __init__(
        self,
        transactions: JobTransactions,
        progress: JobProgressStore,
        *,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        poll_seconds: float = 1.0,
        keep_alive_seconds: float = 15.0,
        # Then the client reconnects, and its token is checked again.
        max_seconds: float = 600.0,
    ) -> None:
        self._transactions = transactions
        self._progress = progress
        self._sleep = sleep
        self._poll_seconds = poll_seconds
        self._keep_alive_seconds = keep_alive_seconds
        self._max_seconds = max_seconds

    async def snapshot(self, job_id: UUID, user_id: UUID, is_admin: bool) -> JobSnapshot:
        async with self._transactions.begin() as store:
            job = (
                await store.jobs.find_by_id(job_id)
                if is_admin
                else await store.jobs.find_by_id_for_owner(job_id, user_id)
            )
        if job is None:
            raise JobNotFoundError("Job not found")  # also for someone else's job
        percent, detail = progress_of(job, await self._progress.load(job_id))
        return JobSnapshot(job, percent, detail)

    async def follow(
        self,
        current: JobSnapshot,
        user_id: UUID,
        is_admin: bool,
        keep_going: Callable[[], Awaitable[bool]] | None = None,
    ) -> AsyncIterator[JobEvent | None]:
        """Yield events from `current` on. None is a keep-alive: nothing new to tell.
        `keep_going` is asked before every new read; False ends the stream."""
        job_id = current.job.id
        sent: tuple[int, int, str | None] | None = None
        last_seq = 0
        elapsed = quiet = 0.0
        while True:
            # `version` covers every change of the job; percent and message change
            # without it (api-contract.md 4.2: each of them is a new event).
            state = (current.job.version, current.percent, current.message)
            if state != sent:
                seq = await self._progress.next_seq(job_id)
                if seq is None:
                    # Counter unavailable: count on within this connection. The client
                    # drops its pair on every new one, so that is all ordering needs.
                    seq = last_seq + 1
                elif seq <= last_seq:
                    return  # lost, or already used here: the client reconnects and resets
                last_seq = seq
                yield JobEvent(current.job, current.percent, current.detail, seq=seq)
                sent, quiet = state, 0.0
            elif quiet >= self._keep_alive_seconds:
                yield None
                quiet = 0.0
            if current.job.status in _STREAM_ENDS:
                return
            if elapsed >= self._max_seconds:
                return
            await self._sleep(self._poll_seconds)
            elapsed += self._poll_seconds
            quiet += self._poll_seconds
            if keep_going is not None and not await keep_going():
                return
            try:
                current = await self.snapshot(job_id, user_id, is_admin)
            except JobNotFoundError:
                return  # deleted with its lesson
            except Exception:
                # Headers are long gone: end the stream, the client reconnects.
                logger.exception("job %s: its progress stream stopped", job_id)
                return
