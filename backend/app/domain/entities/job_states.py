"""State pattern for `Job`: one class per status, each owning its legal moves.

`Job`'s actions never branch on the status: each one is forwarded to the
object for its current status. (Only `__post_init__` looks at the status, to
validate stored data, not to decide behaviour.) A state either performs the move or falls back
to the default here, which rejects it. Adding or changing a rule therefore
touches one state class, not a growing chain of conditions.

Only `Job` imports this module at runtime; the states reach back into the job
only through its private hooks (`_set_status`, `_request_cancel`,
`_record_failure`, `_begin_next_attempt`), so the dependency stays one-directional.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.domain.exceptions import InvalidJobTransitionError
from app.domain.value_objects.job_error_kind import JobErrorKind
from app.domain.value_objects.job_status import JobStatus

if TYPE_CHECKING:
    from app.domain.entities.job import Job


class JobState:
    """Default behaviour: every action is illegal until a subclass allows it."""

    status: JobStatus

    def start(self, job: Job) -> None:
        raise self._illegal("start")

    def advance(self, job: Job, target: JobStatus) -> None:
        raise self._illegal(f"advance to {target.value}")

    def complete(self, job: Job) -> None:
        raise self._illegal("complete")

    def fail(self, job: Job, reason: str, kind: JobErrorKind) -> None:
        raise self._illegal("fail")

    def retry(self, job: Job) -> None:
        raise self._illegal("retry")

    def cancel(self, job: Job) -> None:
        raise self._illegal("cancel")

    def confirm_cancel(self, job: Job) -> None:
        raise self._illegal("confirm the cancellation of")

    def _illegal(self, action: str, why: str | None = None) -> InvalidJobTransitionError:
        message = f"Cannot {action} a job that is {self.status.value}"
        return InvalidJobTransitionError(f"{message}: {why}" if why else message)


class _ActiveState(JobState):
    """States a job can still leave by failing: Pending and every running step."""

    def fail(self, job: Job, reason: str, kind: JobErrorKind) -> None:
        job._record_failure(reason, kind)


class PendingState(_ActiveState):
    status = JobStatus.PENDING

    def start(self, job: Job) -> None:
        job._set_status(JobStatus.DOWNLOADING)

    def cancel(self, job: Job) -> None:
        # Nobody is working on it yet, so there is nothing to wait for.
        job._set_status(JobStatus.CANCELLED)


class _RunningState(_ActiveState):
    """Shared by the states that do work. `allowed` lists legal next steps."""

    allowed: frozenset[JobStatus] = frozenset()

    def advance(self, job: Job, target: JobStatus) -> None:
        if target not in self.allowed:
            raise self._illegal(f"advance to {target.value}")
        job._set_status(target)

    def cancel(self, job: Job) -> None:
        # A worker is busy: only raise the flag. It confirms at its next checkpoint.
        job._request_cancel()

    def confirm_cancel(self, job: Job) -> None:
        if not job.cancel_requested:
            raise self._illegal("confirm the cancellation of", "nobody asked to cancel it")
        job._set_status(JobStatus.CANCELLED)


class DownloadingState(_RunningState):
    status = JobStatus.DOWNLOADING
    # SEGMENTING directly: timed captions mean no transcription is needed.
    allowed = frozenset({JobStatus.TRANSCRIBING, JobStatus.SEGMENTING})


class TranscribingState(_RunningState):
    status = JobStatus.TRANSCRIBING
    allowed = frozenset({JobStatus.SEGMENTING})


class SegmentingState(_RunningState):
    status = JobStatus.SEGMENTING

    def complete(self, job: Job) -> None:
        if job.cancel_requested:
            raise self._illegal("complete", "cancellation was requested")
        job._set_status(JobStatus.DONE)


class DoneState(JobState):
    status = JobStatus.DONE


class FailedState(JobState):
    status = JobStatus.FAILED

    def retry(self, job: Job) -> None:
        self._refuse_unless_retryable(job, "retry")
        job._begin_next_attempt()

    def cancel(self, job: Job) -> None:
        # A failed job that can still be retried is not finished: it would
        # come back to PENDING. Cancelling it is the way to stop that.
        self._refuse_unless_retryable(job, "cancel")
        job._set_status(JobStatus.CANCELLED)

    def _refuse_unless_retryable(self, job: Job, action: str) -> None:
        if job.error_kind is not JobErrorKind.TRANSIENT:
            raise self._illegal(action, "the failure is permanent")
        if job.attempt >= job.max_attempts:
            raise self._illegal(action, "no attempts left")


class CancelledState(JobState):
    status = JobStatus.CANCELLED

    def cancel(self, job: Job) -> None:
        # Idempotent: the user's intent ("this must stop") is already satisfied, so a
        # double click or a client retry is accepted and changes nothing.
        pass

    def confirm_cancel(self, job: Job) -> None:
        # Same reasoning: `fail()` may already have settled the job as CANCELLED when a
        # redelivered message asks the worker to confirm it.
        pass


STATE_FOR_STATUS: dict[JobStatus, JobState] = {
    state.status: state
    for state in (
        PendingState(),
        DownloadingState(),
        TranscribingState(),
        SegmentingState(),
        DoneState(),
        FailedState(),
        CancelledState(),
    )
}
