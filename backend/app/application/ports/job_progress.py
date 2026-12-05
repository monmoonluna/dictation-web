"""JobProgressStore port: short-lived progress beside the durable job.

Best effort by contract: an outage is logged by the adapter, never raised. The job's
`status` in the database stays the truth; without a record, progress follows it.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from app.domain.value_objects.job_status import JobStatus

MAX_MESSAGE = 200  # a status line, not a log


@dataclass(frozen=True)
class JobProgress:
    """`attempt` and `status` say which run and stage it belongs to, so a record left
    from an earlier one is ignored. `message` is shown to the user as it is, so it must
    be a fixed public text (never an exception or a path); None shows the stage's own."""

    attempt: int
    status: JobStatus
    percent: int
    message: str | None = None
    # When the worker reported it; the store fills it in. Not part of equality: two
    # reports saying the same thing are the same progress.
    reported_at: datetime | None = field(default=None, compare=False)

    def __post_init__(self) -> None:
        # Cut here, so every store keeps the record instead of refusing to read it.
        if isinstance(self.message, str) and len(self.message) > MAX_MESSAGE:
            object.__setattr__(self, "message", self.message[:MAX_MESSAGE])


class JobProgressStore(ABC):
    @abstractmethod
    async def save(self, job_id: UUID, progress: JobProgress) -> None:
        """Replace the job's record, unless it belongs to a newer attempt. The check and
        the write are one step, so a worker left over from an earlier attempt cannot
        overwrite the current one. A record without `reported_at` is stamped now."""

    @abstractmethod
    async def load(self, job_id: UUID) -> JobProgress | None:
        """None when missing, unreadable or unavailable."""

    @abstractmethod
    async def next_seq(self, job_id: UUID) -> int | None:
        """The next event number of this job; None when unavailable. The adapter lets an
        unused counter expire: it only has to grow within one stream."""
