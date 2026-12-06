"""RetryMediaJob: run the same job again after a temporary failure.

Invoker of the Command pattern, like SubmitMediaJob: one transaction (Lesson locked
before Job), commit, then a new `ProcessMediaCommand` with the new attempt number, so
a slip left over from the earlier attempt is ignored. *Whether* a job may be retried is
the Job's rule (`FailedState.retry`).
"""

from uuid import UUID

from app.application.ports.command_queue import CommandQueue
from app.application.ports.unit_of_work import UnitOfWork
from app.application.use_cases.publish_job import publish_job
from app.domain.entities.job import Job
from app.domain.exceptions import (
    InvalidJobTransitionError,
    JobAlreadyRunningError,
    JobNotFoundError,
)
from app.domain.repositories.job_repository import JobRepository
from app.domain.repositories.lesson_repository import LessonRepository
from app.domain.value_objects.lesson_status import LessonStatus


class RetryMediaJob:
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

    async def execute(self, job_id: UUID, requested_by: UUID) -> Job:
        # Read without a lock, only to learn the lesson: locks go Lesson -> Job.
        found = await self._jobs.find_by_id_for_owner(job_id, requested_by)
        if found is None:
            raise JobNotFoundError("Job not found")  # also for someone else's job
        lesson = await self._lessons.lock(found.lesson_id)
        if lesson is None:
            raise JobNotFoundError("Job not found")
        if lesson.status is LessonStatus.PROCESSING:
            raise JobAlreadyRunningError("This lesson already has a job in progress")
        if lesson.status is not LessonStatus.FAILED:
            # A newer job may have finished it: an old one must not overwrite that.
            raise InvalidJobTransitionError("Only a job of a failed lesson can be retried")
        if await self._jobs.find_latest_id_for_lesson(lesson.id) != job_id:
            # Under the lesson lock, so no new submission can appear meanwhile.
            raise InvalidJobTransitionError("Only the newest job of a lesson can be retried")

        job = await self._jobs.retry(job_id)
        if job is None:
            raise JobNotFoundError("Job not found")
        lesson.mark_processing()
        await self._lessons.update(
            lesson.id, {"status": lesson.status, "error_message": lesson.error_message}
        )
        # Commit BEFORE publishing: the worker reads the job in its own session.
        await self._uow.commit()
        await publish_job(job, self._lessons, self._jobs, self._queue, self._uow)
        return job
