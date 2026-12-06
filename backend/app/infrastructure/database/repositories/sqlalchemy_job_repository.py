"""SQLAlchemy JobRepository: the only place that knows the `jobs` table layout.

Same rules as the in-memory fake, now on real rows:
- It only flushes; the caller owns the transaction (like the lesson repository).
- The job's state is never written through `update`. `claim`, `fail_pending`,
  `advance` and `fail_running` lock the row (SELECT ... FOR UPDATE), rebuild
  the `Job`, call its action (`start()`, `advance()`, `fail()`, ...) and write
  the result back. Two workers racing for one
  job: the second waits for the lock, then PostgreSQL re-checks the WHERE
  clause, no longer sees a PENDING row, and gets nothing.
- `save` runs in a savepoint, so a refused insert (job already running for the
  lesson, duplicate id) leaves the caller's transaction usable.
- A row that `Job` refuses to load is corrupt data: logged and raised as a
  server-side error, not as a business error.
"""

import logging
from collections.abc import Set
from dataclasses import fields
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities.job import Job
from app.domain.exceptions import InvalidJobError, JobAlreadyRunningError
from app.domain.repositories.job_repository import (
    ACTIVE_STATUSES,
    JobOverview,
    JobOverviewPage,
    JobRepository,
    StaleJob,
    StoredJobUnreadableError,
    require_claimed_step,
)
from app.domain.value_objects.job_error_kind import JobErrorKind
from app.domain.value_objects.job_status import JobStatus
from app.infrastructure.database.models.job_model import JobModel
from app.infrastructure.database.models.lesson_model import LessonModel
from app.infrastructure.database.models.user_model import UserModel

logger = logging.getLogger(__name__)

ONE_RUNNING_JOB_INDEX = "uq_jobs_one_running_per_lesson"

# Same field groups as the in-memory fake: identity never changes, state changes
# only through claim()/fail_pending().
_IDENTITY = frozenset({"id", "lesson_id", "owner_id", "created_at"})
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


class CorruptJobDataError(StoredJobUnreadableError):
    """A stored job row breaks a Job rule. A server-side problem (500), on purpose
    not a DomainError, which the API would show to the user as a 400."""


class SqlAlchemyJobRepository(JobRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_by_id(self, entity_id: UUID) -> Job | None:
        model = await self._session.get(JobModel, entity_id, populate_existing=True)
        return self._to_entity(model) if model else None

    async def find_by_id_for_owner(self, job_id: UUID, owner_id: UUID) -> Job | None:
        # The owner is in the WHERE clause, not in a check after the entity is built:
        # another user's row is never read, so a corrupt one cannot raise
        # CorruptJobDataError and turn the endpoint's 404 into a 500.
        result = await self._session.execute(
            select(JobModel)
            .where(JobModel.id == job_id, JobModel.owner_id == owner_id)
            .execution_options(populate_existing=True)
        )
        model = result.scalar_one_or_none()
        return self._to_entity(model) if model else None

    async def find_all(self) -> list[Job]:
        result = await self._session.execute(select(JobModel).order_by(JobModel.created_at.desc()))
        return [self._to_entity(model) for model in result.scalars()]

    async def find_by_owner(self, owner_id: UUID) -> list[Job]:
        result = await self._session.execute(
            select(JobModel)
            .where(JobModel.owner_id == owner_id)
            .order_by(JobModel.created_at.desc())
        )
        return [self._to_entity(model) for model in result.scalars()]

    async def find_latest_id_for_lesson(self, lesson_id: UUID) -> UUID | None:
        return await self._session.scalar(
            select(JobModel.id)
            .where(JobModel.lesson_id == lesson_id)
            .order_by(JobModel.created_at.desc(), JobModel.id.desc())
            .limit(1)
        )

    async def find_active(
        self, limit: int, offset: int, updated_before: datetime | None = None
    ) -> JobOverviewPage:
        conditions = [JobModel.status.in_(sorted(status.value for status in ACTIVE_STATUSES))]
        if updated_before is not None:
            conditions.append(JobModel.updated_at < updated_before)

        total = await self._session.scalar(
            select(func.count()).select_from(JobModel).where(*conditions)
        )
        # Inner joins lose nothing: both foreign keys are NOT NULL and cascade,
        # so a job never outlives its lesson or its owner.
        result = await self._session.execute(
            select(JobModel, LessonModel.title, UserModel.email)
            .join(LessonModel, LessonModel.id == JobModel.lesson_id)
            .join(UserModel, UserModel.id == JobModel.owner_id)
            .where(*conditions)
            .order_by(JobModel.updated_at, JobModel.id)
            .limit(limit)
            .offset(offset)
            .execution_options(populate_existing=True)
        )
        items: list[JobOverview] = []
        unreadable: list[UUID] = []
        for model, title, email in result.all():
            try:
                job = self._to_entity(model)
            except CorruptJobDataError:
                # Already logged by `_to_entity`. One bad row must not take the
                # monitor down: it is the screen that has to show it.
                unreadable.append(model.id)
                continue
            items.append(JobOverview(job=job, lesson_title=title, owner_email=email))
        return JobOverviewPage(
            items=items,
            total=total or 0,
            limit=limit,
            offset=offset,
            unreadable_job_ids=tuple(unreadable),
        )

    async def save(self, entity: Job) -> Job:
        # Rebuild to run Job.__post_init__ before touching the database.
        validated = Job(**vars(entity))
        model = JobModel(
            id=validated.id, lesson_id=validated.lesson_id, owner_id=validated.owner_id
        )
        self._write(model, validated)
        model.created_at = validated.created_at
        try:
            async with self._session.begin_nested():
                self._session.add(model)
                await self._session.flush()
        except IntegrityError as error:
            if ONE_RUNNING_JOB_INDEX in str(error.orig):
                raise JobAlreadyRunningError("This lesson already has a job in progress") from error
            if "jobs_pkey" in str(error.orig):
                raise ValueError(f"Job {validated.id} already exists; use update()") from error
            raise
        return self._to_entity(model)

    async def update(self, entity_id: UUID, changes: dict[str, object]) -> Job:
        model = await self._session.get(JobModel, entity_id, populate_existing=True)
        if model is None:
            raise KeyError(entity_id)
        unknown = set(changes) - {f.name for f in fields(Job)}
        if unknown:
            raise KeyError(f"Unknown field for Job: {sorted(unknown)}")
        fixed = set(changes) & (_IDENTITY | _STATE)
        if fixed:
            raise ValueError(f"These Job fields cannot be updated directly: {sorted(fixed)}")
        # Validate the whole new version through Job before touching the row.
        updated = Job(**{**vars(self._to_entity(model)), **changes})
        self._write(model, updated)
        await self._session.flush()
        return updated

    async def delete(self, entity_id: UUID) -> None:
        model = await self._session.get(JobModel, entity_id)
        if model is not None:
            await self._session.delete(model)
            await self._session.flush()

    async def claim(self, job_id: UUID, attempt: int) -> Job | None:
        model = await self._lock_pending(job_id, attempt)
        if model is None:
            return None
        job = self._to_entity(model)
        job.start()  # the Job decides what starting means, not the repository
        self._write(model, job)
        await self._session.flush()
        return job

    async def fail_pending(
        self, job_id: UUID, attempt: int, reason: str, kind: JobErrorKind
    ) -> Job | None:
        model = await self._lock_pending(job_id, attempt)
        if model is None:
            return None  # gone or moved on: the "0 rows" rule, not an error
        job = self._to_entity(model)
        job.fail(reason, kind)
        self._write(model, job)
        await self._session.flush()
        return job

    async def advance(
        self, job_id: UUID, attempt: int, current: JobStatus, target: JobStatus
    ) -> Job | None:
        require_claimed_step("advance", current)
        model = await self._lock(job_id, attempt, current)
        if model is None:
            return None
        job = self._to_entity(model)
        # Checked under the lock, so a cancel cannot land between the check and the move.
        if job.cancel_requested:
            job.confirm_cancel()
        else:
            job.advance(target)  # raises before anything is written if the move is illegal
        self._write(model, job)
        await self._session.flush()
        return job

    async def complete(self, job_id: UUID, attempt: int) -> Job | None:
        model = await self._lock(job_id, attempt, JobStatus.SEGMENTING)
        if model is None:
            return None
        job = self._to_entity(model)
        if job.cancel_requested:
            job.confirm_cancel()
        else:
            job.complete()
        self._write(model, job)
        await self._session.flush()
        return job

    async def fail_running(
        self, job_id: UUID, attempt: int, current: JobStatus, reason: str, kind: JobErrorKind
    ) -> Job | None:
        require_claimed_step("fail_running", current)
        model = await self._lock(job_id, attempt, current)
        if model is None:
            return None
        job = self._to_entity(model)
        job.fail(reason, kind)
        self._write(model, job)
        await self._session.flush()
        return job

    async def retry(self, job_id: UUID) -> Job | None:
        model = await self._lock_any(job_id)
        if model is None:
            return None
        job = self._to_entity(model)
        job.retry()
        try:
            # Savepoint: a refused write leaves the caller's transaction usable.
            async with self._session.begin_nested():
                self._write(model, job)
                await self._session.flush()
        except IntegrityError as error:
            if ONE_RUNNING_JOB_INDEX in str(error.orig):
                raise JobAlreadyRunningError("This lesson already has a job in progress") from error
            raise
        return job

    async def cancel(self, job_id: UUID) -> Job | None:
        model = await self._lock_any(job_id)
        if model is None:
            return None
        job = self._to_entity(model)
        job.cancel()
        self._write(model, job)
        await self._session.flush()
        return job

    async def find_stale(
        self, statuses: Set[JobStatus], updated_before: datetime, limit: int, after: UUID | None
    ) -> list[StaleJob]:
        query = select(JobModel.id, JobModel.lesson_id, JobModel.attempt, JobModel.status).where(
            JobModel.status.in_([status.value for status in statuses]),
            JobModel.updated_at < updated_before,
        )
        if after is not None:
            query = query.where(JobModel.id > after)
        rows = await self._session.execute(query.order_by(JobModel.id).limit(limit))
        return [StaleJob(row.id, row.lesson_id, row.attempt, JobStatus(row.status)) for row in rows]

    async def _lock_any(self, job_id: UUID) -> JobModel | None:
        """SELECT ... FOR UPDATE whatever the status: the Job itself refuses a bad action."""
        result = await self._session.execute(
            select(JobModel)
            .where(JobModel.id == job_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()

    async def _lock_pending(self, job_id: UUID, attempt: int) -> JobModel | None:
        """Lock the row only if it is this attempt and still PENDING."""
        return await self._lock(job_id, attempt, JobStatus.PENDING)

    async def _lock(self, job_id: UUID, attempt: int, status: JobStatus) -> JobModel | None:
        """SELECT ... FOR UPDATE, only if the row is still on this attempt and status."""
        result = await self._session.execute(
            select(JobModel)
            .where(
                JobModel.id == job_id,
                JobModel.status == status.value,
                JobModel.attempt == attempt,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()

    @staticmethod
    def _write(model: JobModel, job: Job) -> None:
        """Copy every non-identity field of the entity onto the row."""
        model.status = job.status.value
        model.attempt = job.attempt
        model.max_attempts = job.max_attempts
        model.error = job.error
        model.error_kind = job.error_kind.value if job.error_kind else None
        model.cancel_requested = job.cancel_requested
        model.version = job.version
        model.updated_at = job.updated_at

    @staticmethod
    def _to_entity(model: JobModel) -> Job:
        try:
            return Job(
                id=model.id,
                lesson_id=model.lesson_id,
                owner_id=model.owner_id,
                # Raw column values: Job.__post_init__ coerces them to enums and rejects
                # anything invalid ("" included), so there is one set of reading rules.
                status=model.status,  # type: ignore[arg-type]
                attempt=model.attempt,
                max_attempts=model.max_attempts,
                error=model.error,
                error_kind=model.error_kind,  # type: ignore[arg-type]
                cancel_requested=model.cancel_requested,
                version=model.version,
                created_at=model.created_at,
                updated_at=model.updated_at,
            )
        except (InvalidJobError, ValueError) as error:
            logger.error("corrupt job row %s: %s", model.id, error)
            raise CorruptJobDataError(f"Job {model.id} is stored in an invalid state") from error
