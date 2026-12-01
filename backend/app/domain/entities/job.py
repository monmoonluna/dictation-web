"""Job entity: one attempt-tracked run of the media processing pipeline.

Plain Python like `Lesson`: no queue, no database. The State pattern lives in
`job_states.py`; this class only stores data and forwards each action to the
state object that matches the current status.
"""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from app.domain.entities.job_states import STATE_FOR_STATUS, JobState
from app.domain.exceptions import InvalidJobError
from app.domain.value_objects.job_error_kind import JobErrorKind
from app.domain.value_objects.job_status import JobStatus


@dataclass
class Job:
    id: uuid.UUID
    lesson_id: uuid.UUID
    owner_id: uuid.UUID
    status: JobStatus = JobStatus.PENDING
    attempt: int = 1
    max_attempts: int = 3
    error: str | None = None
    error_kind: JobErrorKind | None = None
    cancel_requested: bool = False
    # Counts every observable change, so readers can detect one without a clock.
    version: int = 1
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def __post_init__(self) -> None:
        # A job rebuilt from storage may carry plain strings; turn them into enums.
        try:
            self.status = JobStatus(self.status)
            if self.error_kind is not None:
                self.error_kind = JobErrorKind(self.error_kind)
        except ValueError as exc:
            raise InvalidJobError(f"Unknown job status or error kind: {exc}") from exc
        if self.max_attempts < 1:
            raise InvalidJobError("A job needs at least one attempt")
        if not 1 <= self.attempt <= self.max_attempts:
            raise InvalidJobError("The attempt number must be between 1 and max_attempts")
        # Combinations the transition methods can never produce.
        if self.cancel_requested and self.status in (JobStatus.DONE, JobStatus.FAILED):
            raise InvalidJobError(f"A {self.status.value} job cannot carry a cancel request")
        if self.status is JobStatus.FAILED and self.error_kind is None:
            raise InvalidJobError("A FAILED job needs an error kind")

    @classmethod
    def create(cls, lesson_id: uuid.UUID, owner_id: uuid.UUID, max_attempts: int = 3) -> "Job":
        """A brand new job. The id comes from the domain, like `Lesson.create`."""
        return cls(
            id=uuid.uuid4(), lesson_id=lesson_id, owner_id=owner_id, max_attempts=max_attempts
        )

    @property
    def state(self) -> JobState:
        return STATE_FOR_STATUS[self.status]

    # --- actions: each one is delegated to the current state ----------------

    def start(self) -> None:
        self.state.start(self)

    def advance(self, target: JobStatus) -> None:
        self.state.advance(self, target)

    def complete(self) -> None:
        self.state.complete(self)

    def fail(self, reason: str, kind: JobErrorKind) -> None:
        self.state.fail(self, reason, kind)

    def retry(self) -> None:
        self.state.retry(self)

    def cancel(self) -> None:
        self.state.cancel(self)

    def confirm_cancel(self) -> None:
        self.state.confirm_cancel(self)

    # --- hook used by the states --------------------------------------------

    def _touch(self) -> None:
        """Record one observable change: bump the counter and stamp the time."""
        self.version += 1
        self.updated_at = datetime.now(UTC)

    def _set_status(self, status: JobStatus) -> None:
        self.status = status
        self._touch()

    def _request_cancel(self) -> None:
        """Raise the flag and record the change, so the request is visible to readers."""
        if not self.cancel_requested:
            self.cancel_requested = True
            self._touch()

    def _record_failure(self, reason: str, kind: JobErrorKind) -> None:
        self.error = reason
        self.error_kind = kind
        # The user already asked to stop: that wish wins over "failed", so a FAILED
        # job never carries a dangling cancel request and can never be retried.
        self._set_status(JobStatus.CANCELLED if self.cancel_requested else JobStatus.FAILED)

    def _begin_next_attempt(self) -> None:
        self.attempt += 1
        self.error = None
        self.error_kind = None
        self._set_status(JobStatus.PENDING)
