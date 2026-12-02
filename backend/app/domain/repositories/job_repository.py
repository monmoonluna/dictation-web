"""Job persistence contract.

Extends the shared BaseRepository port, like `LessonRepository`, so the project
keeps a single CRUD contract. Anything specific to jobs is added here.
"""

from abc import abstractmethod
from uuid import UUID

from app.domain.entities.job import Job
from app.domain.ports.repository import BaseRepository
from app.domain.value_objects.job_error_kind import JobErrorKind


class JobRepository(BaseRepository[Job, UUID]):
    """Rule for every adapter: the job's *state* (status, attempt, error, error_kind,
    cancel_requested, version) is never written through the generic `update`. Only
    the dedicated methods below change it, and they do so by calling the `Job`
    action, so the State rules and the version bump cannot be skipped.
    """

    @abstractmethod
    async def find_by_owner(self, owner_id: UUID) -> list[Job]:
        """Every job started by this user, newest first."""

    @abstractmethod
    async def fail_pending(
        self, job_id: UUID, attempt: int, reason: str, kind: JobErrorKind
    ) -> Job | None:
        """Fail the stored job with `job.fail(reason, kind)` if it is still PENDING on `attempt`.

        Used when the command could not be queued. Returns the failed job, or None
        and writes nothing when the job is gone (its lesson was deleted) or already
        moved on (for example cancelled): the "0 rows" rule of PART_C_DESIGN.md, not
        an error. It takes plain values, not a Job, so a caller cannot slip other
        changes in. The SQL adapter locks the row with SELECT ... WHERE id = :id AND
        status = 'PENDING' AND attempt = :attempt FOR UPDATE, then calls job.fail().
        """

    @abstractmethod
    async def claim(self, job_id: UUID, attempt: int) -> Job | None:
        """Atomically move a PENDING job of this attempt to DOWNLOADING.

        Returns the started job to the one caller that wins. Returns None for
        everyone else: unknown job, a different attempt, or a job that is no
        longer PENDING (already claimed, cancelled, finished).

        Checking and changing the status must be one indivisible step, or two
        workers could both believe they own the job. The SQL adapter locks the
        row with SELECT ... WHERE id = :id AND status = 'PENDING' AND
        attempt = :attempt FOR UPDATE, then calls job.start(), which bumps the
        version. A second worker waits for the lock, then no longer matches.
        """
