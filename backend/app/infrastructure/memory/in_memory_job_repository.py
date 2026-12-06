"""In-memory JobRepository.

Lets the queue, the handler and the worker be tested without a database,
which is the point of the Repository pattern. Copy-on-read like the lesson
repository: a caller must write back (`update`) to make a change real.
`save` is an insert, as the port says. `update` refuses unknown fields, identity
fields and state fields; state changes only through claim(), fail_pending(), advance() and
fail_running(), which call the Job action on a copy of the stored job.
"""

from collections.abc import Set
from copy import deepcopy
from dataclasses import fields
from datetime import datetime
from uuid import UUID

from app.domain.entities.job import Job
from app.domain.exceptions import JobAlreadyRunningError
from app.domain.repositories.job_repository import (
    ACTIVE_STATUSES,
    JobOverview,
    JobOverviewPage,
    JobRepository,
    StaleJob,
    require_claimed_step,
)
from app.domain.value_objects.job_error_kind import JobErrorKind
from app.domain.value_objects.job_status import JobStatus

# Set once by Job.create and never changed by any transition.
_IDENTITY = frozenset({"id", "lesson_id", "owner_id", "created_at"})
# Changed only through Job actions, via claim() and fail_pending(): see JobRepository.
_FINISHED = frozenset({JobStatus.DONE, JobStatus.FAILED, JobStatus.CANCELLED})
_STATE = frozenset(
    {
        "status",
        "attempt",
        "max_attempts",
        "error",
        "error_kind",
        "cancel_requested",
        "version",
        "updated_at",
    }
)


class InMemoryJobRepository(JobRepository):
    def __init__(self, jobs: list[Job] | None = None) -> None:
        self._jobs: dict[UUID, Job] = {job.id: deepcopy(job) for job in (jobs or [])}

    async def find_by_id(self, entity_id: UUID) -> Job | None:
        job = self._jobs.get(entity_id)
        return deepcopy(job) if job else None

    async def find_all(self) -> list[Job]:
        return [deepcopy(job) for job in self._jobs.values()]

    async def find_by_id_for_owner(self, job_id: UUID, owner_id: UUID) -> Job | None:
        job = self._jobs.get(job_id)
        return deepcopy(job) if job is not None and job.owner_id == owner_id else None

    async def find_by_owner(self, owner_id: UUID) -> list[Job]:
        owned = [job for job in self._jobs.values() if job.owner_id == owner_id]
        return [deepcopy(job) for job in sorted(owned, key=lambda j: j.created_at, reverse=True)]

    async def find_latest_id_for_lesson(self, lesson_id: UUID) -> UUID | None:
        jobs = [job for job in self._jobs.values() if job.lesson_id == lesson_id]
        if not jobs:
            return None
        return max(jobs, key=lambda job: (job.created_at, job.id)).id

    async def find_active(
        self, limit: int, offset: int, updated_before: datetime | None = None
    ) -> JobOverviewPage:
        # No lessons or users in here, so the two labels stay None.
        active = [
            job
            for job in self._jobs.values()
            if job.status in ACTIVE_STATUSES
            and (updated_before is None or job.updated_at < updated_before)
        ]
        active.sort(key=lambda job: (job.updated_at, job.id))
        return JobOverviewPage(
            items=[JobOverview(job=deepcopy(job)) for job in active[offset : offset + limit]],
            total=len(active),
            limit=limit,
            offset=offset,
        )

    async def save(self, entity: Job) -> Job:
        # Rebuild to run Job.__post_init__ in case the caller mutated fields directly.
        validated = Job(**vars(entity))
        # The port says save is an insert; a SQL table would refuse the duplicate key.
        if validated.id in self._jobs:
            raise ValueError(f"Job {validated.id} already exists; use update()")
        if validated.status not in _FINISHED and any(
            job.lesson_id == validated.lesson_id and job.status not in _FINISHED
            for job in self._jobs.values()
        ):
            # Same rule as the partial unique index on the jobs table.
            raise JobAlreadyRunningError("This lesson already has a job in progress")
        self._jobs[validated.id] = deepcopy(validated)
        return deepcopy(validated)

    async def update(self, entity_id: UUID, changes: dict[str, object]) -> Job:
        job = self._jobs[entity_id]
        unknown = set(changes) - {f.name for f in fields(Job)}
        if unknown:
            raise KeyError(f"Unknown field for Job: {sorted(unknown)}")
        fixed = set(changes) & (_IDENTITY | _STATE)
        if fixed:
            # Identity never changes (a new id would be stored under the old key), and
            # state changes go through claim()/fail_pending(), which call the Job action.
            raise ValueError(f"These Job fields cannot be updated directly: {sorted(fixed)}")
        # Build the new version first: Job.__post_init__ validates it, and the stored
        # job is replaced only when every change is valid (never half-applied).
        updated = Job(**{**vars(job), **changes})
        self._jobs[entity_id] = updated
        return deepcopy(updated)

    async def fail_pending(
        self, job_id: UUID, attempt: int, reason: str, kind: JobErrorKind
    ) -> Job | None:
        stored = self._jobs.get(job_id)
        if stored is None or stored.status is not JobStatus.PENDING or stored.attempt != attempt:
            return None
        failed = deepcopy(stored)
        failed.fail(reason, kind)  # the Job decides what failing means, like claim()/start()
        self._jobs[job_id] = failed
        return deepcopy(failed)

    async def claim(self, job_id: UUID, attempt: int) -> Job | None:
        # No `await` between the check and the change, so under asyncio nothing
        # else can run in the middle: that is what makes this step atomic here.
        job = self._jobs.get(job_id)
        if job is None or job.attempt != attempt or job.status is not JobStatus.PENDING:
            return None
        job.start()  # the Job decides what starting means, not the repository
        return deepcopy(job)

    async def advance(
        self, job_id: UUID, attempt: int, current: JobStatus, target: JobStatus
    ) -> Job | None:
        require_claimed_step("advance", current)
        stored = self._running(job_id, attempt, current)
        if stored is None:
            return None
        moved = deepcopy(stored)  # change a copy: a refused move leaves the stored job intact
        if moved.cancel_requested:
            moved.confirm_cancel()
        else:
            moved.advance(target)
        self._jobs[job_id] = moved
        return deepcopy(moved)

    async def complete(self, job_id: UUID, attempt: int) -> Job | None:
        stored = self._running(job_id, attempt, JobStatus.SEGMENTING)
        if stored is None:
            return None
        finished = deepcopy(stored)
        if finished.cancel_requested:
            finished.confirm_cancel()
        else:
            finished.complete()
        self._jobs[job_id] = finished
        return deepcopy(finished)

    async def fail_running(
        self, job_id: UUID, attempt: int, current: JobStatus, reason: str, kind: JobErrorKind
    ) -> Job | None:
        require_claimed_step("fail_running", current)
        stored = self._running(job_id, attempt, current)
        if stored is None:
            return None
        failed = deepcopy(stored)
        failed.fail(reason, kind)
        self._jobs[job_id] = failed
        return deepcopy(failed)

    def _running(self, job_id: UUID, attempt: int, current: JobStatus) -> Job | None:
        """The stored job, only if it is still this attempt on this step."""
        job = self._jobs.get(job_id)
        if job is None or job.attempt != attempt or job.status is not current:
            return None
        return job

    async def retry(self, job_id: UUID) -> Job | None:
        stored = self._jobs.get(job_id)
        if stored is None:
            return None
        retried = deepcopy(stored)
        retried.retry()
        if any(
            job.lesson_id == stored.lesson_id and job.status not in _FINISHED
            for job in self._jobs.values()
        ):
            raise JobAlreadyRunningError("This lesson already has a job in progress")
        self._jobs[job_id] = retried
        return deepcopy(retried)

    async def cancel(self, job_id: UUID) -> Job | None:
        stored = self._jobs.get(job_id)
        if stored is None:
            return None
        cancelled = deepcopy(stored)
        cancelled.cancel()
        self._jobs[job_id] = cancelled
        return deepcopy(cancelled)

    async def find_stale(
        self, statuses: Set[JobStatus], updated_before: datetime, limit: int, after: UUID | None
    ) -> list[StaleJob]:
        found = sorted(
            (
                job
                for job in self._jobs.values()
                if job.status in statuses
                and job.updated_at < updated_before
                and (after is None or job.id > after)
            ),
            key=lambda job: job.id,
        )
        return [StaleJob(j.id, j.lesson_id, j.attempt, j.status) for j in found[:limit]]

    async def delete(self, entity_id: UUID) -> None:
        self._jobs.pop(entity_id, None)
