"""SubmitMediaJob: accept a processing request and queue it.

This is the *invoker* of the Command pattern: it writes the order slip
(`ProcessMediaCommand`) and drops it in the mailbox (`CommandQueue`). It does
no media work at all. The API returns the job id right away and the worker does
the heavy lifting later.

Transaction boundary: the job and the lesson are committed (UnitOfWork) before
the command is published, because the worker reads the job in its own session.

Order matters. Everything that can be refused (lesson not visible: 404, not the
owner: 403, a job already running or a lesson already ready: 409) is checked before
anything is saved or queued, so a refused request leaves no trace.
"""

from uuid import UUID

from app.application.ports.command_queue import CommandQueue
from app.application.ports.unit_of_work import UnitOfWork
from app.application.use_cases.publish_job import publish_job
from app.domain.entities.job import Job
from app.domain.entities.lesson import Lesson
from app.domain.exceptions import (
    ForbiddenError,
    InvalidJobTransitionError,
    JobAlreadyRunningError,
    LessonNotFoundError,
)
from app.domain.repositories.job_repository import JobRepository
from app.domain.repositories.lesson_repository import LessonRepository
from app.domain.value_objects.lesson_status import LessonStatus


class SubmitMediaJob:
    def __init__(
        self,
        lessons: LessonRepository,
        jobs: JobRepository,
        queue: CommandQueue,
        uow: UnitOfWork,
    ) -> None:
        self._lessons = lessons
        self._jobs = jobs
        self._queue = queue
        self._uow = uow

    async def execute(self, lesson_id: UUID, requested_by: UUID) -> Job:
        # Lock, not just read: a concurrent delete of the lesson now waits for our
        # commit (its CASCADE then removes the job) instead of committing between this
        # read and the job insert, which broke the foreign key (500). If the delete won
        # first, lock() returns None: the 404 below. It also keeps Lesson -> Job order.
        lesson = await self._lessons.lock(lesson_id)
        # api-contract.md: what the caller may not see is a 404, never a 403 (same
        # rule as the lesson use cases). A public lesson is visible, so 403 is fine.
        if lesson is None or not lesson.is_readable_by(requested_by):
            raise LessonNotFoundError("Lesson not found")
        if not lesson.is_owned_by(requested_by):
            raise ForbiddenError("Only the owner can process this lesson")
        if lesson.status is LessonStatus.PROCESSING:
            # The contract's own code for this case (409), not the lesson's generic error.
            # The database backs it up with a partial unique index (wave 2b).
            raise JobAlreadyRunningError("This lesson already has a job in progress")
        if lesson.status is LessonStatus.READY:
            # For now: attempts only remember a sentence number (issue #50).
            raise InvalidJobTransitionError("This lesson has already been processed")

        lesson.mark_processing()
        job = Job.create(lesson_id=lesson.id, owner_id=requested_by)

        await self._jobs.save(job)
        await self._save_lesson(lesson)
        # Commit BEFORE publishing: a worker may take the command at once and read
        # the job in its own session, which only sees committed rows.
        await self._uow.commit()
        await publish_job(job, self._lessons, self._jobs, self._queue, self._uow)
        return job

    async def _save_lesson(self, lesson: Lesson) -> None:
        await self._lessons.update(
            lesson.id,
            # Not `updated_at`: the lesson repository stamps it itself (`onupdate` in
            # SQL) and refuses it as a field, as A's SqlAlchemyLessonRepository does.
            {"status": lesson.status, "error_message": lesson.error_message},
        )
