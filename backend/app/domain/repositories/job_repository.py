"""Job persistence contract.

Extends the shared BaseRepository port, like `LessonRepository`, so the project
keeps a single CRUD contract. Anything specific to jobs is added here.
"""

from abc import abstractmethod
from collections.abc import Set
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.domain.entities.job import Job
from app.domain.exceptions import InvalidJobError
from app.domain.ports.repository import BaseRepository
from app.domain.value_objects.job_error_kind import JobErrorKind
from app.domain.value_objects.job_status import JobStatus

# The steps a claimed job can be in. `advance` and `fail_running` only work on these: a
# PENDING job has its own paths (`claim`, `fail_pending`) and a finished one is done.
CLAIMED_STATUSES = frozenset({JobStatus.DOWNLOADING, JobStatus.TRANSCRIBING, JobStatus.SEGMENTING})
# Every status a job can still leave: waiting for a worker, or claimed by one.
ACTIVE_STATUSES = frozenset({JobStatus.PENDING}) | CLAIMED_STATUSES


@dataclass(frozen=True)
class JobOverview:
    """A job plus the two labels an operator needs to recognise it.

    The title and the email belong to other aggregates, so they are read-only
    companions here rather than fields of `Job`. Either may be None when an
    adapter has no way to look them up (the in-memory one, unless told).
    """

    job: Job
    lesson_title: str | None = None
    owner_email: str | None = None


@dataclass(frozen=True)
class JobOverviewPage:
    """`unreadable_job_ids` are rows of this page that break a Job rule and
    could not be loaded. They are counted in `total` but absent from `items`,
    so a page can hold fewer items than `limit` without being the last one."""

    items: list[JobOverview]
    total: int
    limit: int
    offset: int
    unreadable_job_ids: tuple[UUID, ...] = ()


def require_claimed_step(method: str, current: JobStatus) -> None:
    """Shared by every adapter, so the rule cannot drift between them. Raises
    before anything is read or locked: passing another step is a caller bug, not
    the "0 rows" case. `method` names the caller in the message."""
    if current not in CLAIMED_STATUSES:
        raise InvalidJobError(f"{method} needs a claimed step, got {current!r}")


@dataclass(frozen=True)
class StaleJob:
    """What a sweep needs. Not a `Job`: one corrupt row must not block the whole list."""

    job_id: UUID
    lesson_id: UUID
    attempt: int
    status: JobStatus


class StoredJobUnreadableError(Exception):
    """A stored job breaks a Job rule and cannot be loaded (corrupt data).

    Part of the port contract so the application can react without knowing the
    adapter: waiting never repairs the row, so a command for it is dropped, not
    retried. On purpose not a DomainError, which the API would show as a 400.
    """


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
    async def find_latest_id_for_lesson(self, lesson_id: UUID) -> UUID | None:
        """Id of the lesson's most recently created job; None when it has none.
        Only the id, so a corrupt newer row cannot break the caller."""

    @abstractmethod
    async def find_by_id_for_owner(self, job_id: UUID, owner_id: UUID) -> Job | None:
        """This job, but only if `owner_id` started it; None otherwise.

        Not the same as `find_by_id` plus an owner check in the caller: the owner
        is part of the lookup, so an adapter must not read someone else's row at
        all. A corrupt row belonging to another user therefore cannot turn a 404
        into a 500 and tell the caller the id exists. `GET /jobs/{id}` uses this
        for an ordinary user; an admin reads any job through `find_by_id`.
        """

    @abstractmethod
    async def find_active(
        self, limit: int, offset: int, updated_before: datetime | None = None
    ) -> JobOverviewPage:
        """One page of jobs that have not finished, from every user (admin monitor).

        Least recently updated first, so the jobs most likely to be stuck lead
        the list. With `updated_before`, only jobs untouched since that moment:
        the filter is part of the query, so `total` counts the same rows the
        pages hold. Filtering a page afterwards would make the two disagree.

        A stored row that cannot be loaded must not raise here: this listing is
        where an operator goes to find such a row. An adapter reports its id in
        `unreadable_job_ids` and carries on with the rest of the page.
        """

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

    @abstractmethod
    async def advance(
        self, job_id: UUID, attempt: int, current: JobStatus, target: JobStatus
    ) -> Job | None:
        """Move a claimed job from `current` to the next step `target`, as one locked step.

        This is the worker's checkpoint between two steps. Under the same row lock it
        also reads the cancel flag: if a cancel was requested it calls
        `job.confirm_cancel()` and returns the CANCELLED job instead of moving on, so
        nothing can slip in between "check the flag" and "change the status". The
        caller stops when the returned job is not in `target`.

        Returns None and writes nothing when the row is gone or no longer on `attempt`
        and `current` (the "0 rows" rule). `current` must be one of CLAIMED_STATUSES,
        otherwise InvalidJobError before anything is read. `target` is only checked when
        the row matches and no cancel is requested: then an illegal one raises
        `InvalidJobTransitionError` from the Job and changes nothing.
        """

    @abstractmethod
    async def complete(self, job_id: UUID, attempt: int) -> Job | None:
        """Finish a SEGMENTING job of this attempt, as one locked step.

        Like `advance`, the cancel flag is read under the row lock: a requested cancel
        is confirmed (the CANCELLED job is returned) and the caller must then drop its
        result. The caller writes the sentences in the same transaction, so a failed
        write takes the DONE back too. Same "0 rows" rule as `advance`.
        """

    @abstractmethod
    async def fail_running(
        self, job_id: UUID, attempt: int, current: JobStatus, reason: str, kind: JobErrorKind
    ) -> Job | None:
        """Fail a claimed job that is still on `attempt` and `current`, through `job.fail()`.

        The Job keeps its own rule: with a pending cancel request it ends CANCELLED,
        not FAILED. Same "0 rows" rule as `advance`. `current` must be one of
        CLAIMED_STATUSES, otherwise InvalidJobError and nothing is written.
        """

    @abstractmethod
    async def retry(self, job_id: UUID) -> Job | None:
        """Start the next attempt with `job.retry()`, under the row lock. None if gone.

        An illegal retry raises InvalidJobTransitionError; JobAlreadyRunningError when
        the lesson already has another running job. Nothing is written in either case.
        The caller locks the lesson first (order Lesson -> Job).
        """

    @abstractmethod
    async def cancel(self, job_id: UUID) -> Job | None:
        """Call `job.cancel()` under the row lock. None if gone; same lock order."""

    @abstractmethod
    async def find_stale(
        self, statuses: Set[JobStatus], updated_before: datetime, limit: int, after: UUID | None
    ) -> list[StaleJob]:
        """Jobs in `statuses` unchanged since `updated_before`, ordered by id, from the one
        after `after`. A plain read without locks: the caller's write checks again."""
