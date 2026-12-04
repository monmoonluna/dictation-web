"""publish_job: queue a committed PENDING job, or record why it could not be queued.

Shared by SubmitMediaJob (first attempt) and RetryMediaJob (next attempts).
"""

from app.application.commands.process_media import ProcessMediaCommand
from app.application.ports.command_queue import CommandQueue
from app.application.ports.unit_of_work import UnitOfWork
from app.domain.entities.job import Job
from app.domain.exceptions import QueueUnavailableError
from app.domain.repositories.job_repository import JobRepository
from app.domain.repositories.lesson_repository import LessonRepository
from app.domain.value_objects.job_error_kind import JobErrorKind


async def publish_job(
    job: Job,
    lessons: LessonRepository,
    jobs: JobRepository,
    queue: CommandQueue,
    uow: UnitOfWork,
) -> None:
    try:
        await queue.publish(ProcessMediaCommand.for_job(job))
    except QueueUnavailableError as error:
        # Record why instead of leaving the job Pending and the lesson "processing".
        reason = f"Could not queue the job: {error}"
        # Lock Lesson BEFORE calling fail_pending() so the lock order is always
        # Lesson -> Job (same as DELETE FROM lessons + ON DELETE CASCADE).
        # Only write Lesson FAILED after fail_pending() succeeds, so a cancelled/claimed
        # job (0 rows) leaves the lesson untouched.
        lesson = await lessons.lock(job.lesson_id)
        failed = None
        if lesson is not None:
            failed = await jobs.fail_pending(job.id, job.attempt, reason, JobErrorKind.TRANSIENT)
        if lesson is None or failed is None:
            # Lesson gone, or the job already moved on: nothing to record. Roll back
            # now so the lesson row lock is released at once, not at request end.
            await uow.rollback()
        else:
            lesson.mark_failed(reason)
            await lessons.update(
                lesson.id, {"status": lesson.status, "error_message": lesson.error_message}
            )
            await uow.commit()
        raise
