"""CancelMediaJob: ask a job to stop.

The Job decides what that means (State pattern): a waiting job is cancelled at once, a
running one only gets a flag the worker confirms at its next checkpoint, and repeating
the request changes nothing.
"""

from uuid import UUID

from app.application.ports.unit_of_work import UnitOfWork
from app.application.use_cases.job_messages import CANCELLED_MESSAGE
from app.domain.entities.job import Job
from app.domain.exceptions import JobNotFoundError
from app.domain.repositories.job_repository import JobRepository
from app.domain.repositories.lesson_repository import LessonRepository
from app.domain.value_objects.job_status import JobStatus


class CancelMediaJob:
    def __init__(self, lessons: LessonRepository, jobs: JobRepository, uow: UnitOfWork) -> None:
        self._lessons = lessons
        self._jobs = jobs
        self._uow = uow

    async def execute(self, job_id: UUID, requested_by: UUID) -> Job:
        found = await self._jobs.find_by_id_for_owner(job_id, requested_by)
        if found is None:
            raise JobNotFoundError("Job not found")  # also for someone else's job
        lesson = await self._lessons.lock(found.lesson_id)
        # Read again under the lesson lock. From here only a worker's claim can still
        # move a PENDING job, and then `cancel` below returns a running job.
        before = await self._jobs.find_by_id_for_owner(job_id, requested_by)
        if lesson is None or before is None:
            raise JobNotFoundError("Job not found")
        job = await self._jobs.cancel(job_id)
        if job is None:
            raise JobNotFoundError("Job not found")
        # Only a job that was still waiting owns the lesson's PROCESSING. An old FAILED
        # or CANCELLED job does not: a newer job may be running on the lesson.
        if before.status is JobStatus.PENDING and job.status is JobStatus.CANCELLED:
            # Provisional (A and E): the lesson has no CANCELLED status. Leaving it
            # PROCESSING would refuse every later submission with a 409.
            lesson.mark_failed(CANCELLED_MESSAGE)
            await self._lessons.update(
                lesson.id, {"status": lesson.status, "error_message": lesson.error_message}
            )
        await self._uow.commit()
        return job
