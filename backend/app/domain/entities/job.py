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

_MAY_CARRY_CANCEL_REQUEST = frozenset(
    {JobStatus.DOWNLOADING, JobStatus.TRANSCRIBING, JobStatus.SEGMENTING, JobStatus.CANCELLED}
)
# CANCELLED may keep the failure that lost to a cancel request (see `_record_failure`).
_MAY_CARRY_ERROR = frozenset({JobStatus.FAILED, JobStatus.CANCELLED})


def _as_int(value: object) -> int:
    """An int, or a string of plain ASCII digits. Bools, floats and anything else are refused."""
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, str) and value.isascii() and value.isdigit():
        return int(value)
    raise TypeError(f"expected an integer, got {value!r}")


def _as_uuid(value: object) -> uuid.UUID:
    if isinstance(value, uuid.UUID):
        return value
    if not isinstance(value, str):
        raise TypeError(f"expected a UUID, got {value!r}")
    return uuid.UUID(value)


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
        """Check every field, so a job rebuilt from storage is as valid as a new one.

        Built for typed rows: ids, enums and counts are also accepted as strings and
        coerced, but `cancel_requested` must already be a bool and the timestamps aware
        datetimes. An adapter that reads JSON or Redis converts those two first.
        Anything invalid, or a combination the transition methods can never produce,
        is an `InvalidJobError`, never a bare `TypeError`/`ValueError` leaking out.
        `updated_at < created_at` is not checked: wall clocks can step backwards.
        """
        self._coerce_fields()
        if self.max_attempts < 1:
            raise InvalidJobError("A job needs at least one attempt")
        if not 1 <= self.attempt <= self.max_attempts:
            raise InvalidJobError("The attempt number must be between 1 and max_attempts")
        if self.version < 1:
            raise InvalidJobError("The version starts at 1")
        self._reject_impossible_combinations()

    def _coerce_fields(self) -> None:
        try:
            self.id = _as_uuid(self.id)
            self.lesson_id = _as_uuid(self.lesson_id)
            self.owner_id = _as_uuid(self.owner_id)
            self.status = JobStatus(self.status)
            if self.error_kind is not None:
                self.error_kind = JobErrorKind(self.error_kind)
            self.attempt = _as_int(self.attempt)
            self.max_attempts = _as_int(self.max_attempts)
            self.version = _as_int(self.version)
        except (TypeError, ValueError) as exc:
            raise InvalidJobError(f"A job field has an invalid value: {exc}") from exc
        if not isinstance(self.cancel_requested, bool):
            raise InvalidJobError("cancel_requested must be a bool")
        if self.error is not None and (not isinstance(self.error, str) or not self.error.strip()):
            raise InvalidJobError("error must be a non-empty string")
        for stamp in (self.created_at, self.updated_at):
            if not isinstance(stamp, datetime) or stamp.tzinfo is None:
                raise InvalidJobError("Timestamps must be timezone-aware datetimes")

    def _reject_impossible_combinations(self) -> None:
        """States the transition methods can never produce, so a corrupt row is caught."""
        # The flag is only raised on a running job, and survives only into CANCELLED.
        if self.cancel_requested and self.status not in _MAY_CARRY_CANCEL_REQUEST:
            raise InvalidJobError(f"A {self.status.value} job cannot carry a cancel request")
        # `_record_failure` writes both together; `_begin_next_attempt` clears both.
        if (self.error is None) != (self.error_kind is None):
            raise InvalidJobError("error and error_kind must be set together")
        if self.error_kind is not None and self.status not in _MAY_CARRY_ERROR:
            raise InvalidJobError(f"A {self.status.value} job cannot carry an error")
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
        # Coerce before the state sees it, as `_record_failure` does with `kind`: a plain
        # string would pass `in allowed` (StrEnum) and be stored as a str, breaking `is`.
        try:
            target = JobStatus(target)
        except ValueError as exc:
            raise InvalidJobError(f"Unknown job status: {target!r}") from exc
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
        # Check before changing anything, so a refused failure leaves the job intact and
        # the job never holds what `__post_init__` would reject on reload.
        if not isinstance(reason, str) or not reason.strip():
            raise InvalidJobError("A failure needs a non-empty reason")
        try:
            kind = JobErrorKind(kind)
        except ValueError as exc:
            raise InvalidJobError(f"Unknown error kind: {kind!r}") from exc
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
