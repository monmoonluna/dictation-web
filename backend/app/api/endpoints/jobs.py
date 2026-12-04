"""Submitting a lesson for processing, and reading a job's state.

Two routers, one feature. `POST /lessons/{id}/jobs` is a sub-resource of a
lesson; `GET /jobs/{id}` is addressed on its own, because the client holds a
job id and nothing else once the lesson page has navigated away.

Why a separate endpoint instead of `POST /lessons` returning 202: creating a
lesson record and asking for it to be processed are different operations, so
resubmitting a failed lesson is this same call again, and it creates a new job.
(Running the *same* job again is `POST /jobs/{id}/retry`, a different operation.)
It also keeps `POST /lessons` at 201, which is what the frontend already builds
against (see docs/api-contract.md section 4.1).

A queue failure marks the lesson `failed`, not `draft`: nothing will pick the
job up, so the lesson is one that was submitted and failed rather than a draft
still waiting to be sent -- the same state the worker leaves behind when the
job itself fails, which is one state for E to render instead of two. Resubmit
is this call again and creates a new job.
"""

from uuid import UUID

from fastapi import APIRouter, Response, status

from app.api.dependencies.auth import CurrentUserDep
from app.api.dependencies.jobs import JobRepositoryDep, SubmitMediaJobDep
from app.api.dependencies.rate_limit import JobRateLimitDep
from app.api.schemas.errors import (
    AUTH_RESPONSES,
    JOB_CONFLICT_RESPONSE,
    NOT_FOUND_RESPONSE,
    RATE_LIMIT_RESPONSE,
    VALIDATION_RESPONSE,
)
from app.api.schemas.jobs import JobResponse
from app.domain.entities.job import Job
from app.domain.entities.user import User
from app.domain.exceptions import JobNotFoundError
from app.domain.value_objects.role import Role

router = APIRouter(prefix="/jobs", tags=["jobs"], responses={**AUTH_RESPONSES})

lesson_jobs_router = APIRouter(prefix="/lessons", tags=["jobs"], responses={**AUTH_RESPONSES})


def _response(job: Job) -> JobResponse:
    return JobResponse(
        job_id=job.id,
        lesson_id=job.lesson_id,
        status=job.status,
        attempt=job.attempt,
        max_attempts=job.max_attempts,
        version=job.version,
        error=job.error,
        error_kind=job.error_kind,
        cancel_requested=job.cancel_requested,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


def _is_admin(user: User) -> bool:
    return user.role is Role.ADMIN


@lesson_jobs_router.post(
    "/{lesson_id}/jobs",
    response_model=JobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Submit a lesson for processing",
    responses={
        **NOT_FOUND_RESPONSE,
        **JOB_CONFLICT_RESPONSE,
        **RATE_LIMIT_RESPONSE,
        **VALIDATION_RESPONSE,
        503: {
            "description": (
                "The queue could not be reached (code QUEUE_UNAVAILABLE). The job is "
                "recorded as FAILED/TRANSIENT and the lesson becomes `failed` with it, "
                "so do not keep showing the lesson as a draft. The same call resubmits "
                "it, creating a new job. A job that was cancelled or already claimed "
                "leaves the lesson as it was."
            )
        },
    },
)
async def submit_lesson_for_processing(
    lesson_id: UUID,
    current_user: CurrentUserDep,
    use_case: SubmitMediaJobDep,
    rate_limit: JobRateLimitDep,
    response: Response,
) -> JobResponse:
    """202, not 201: the work is accepted, not finished.

    `requested_by` comes from the token. The use case refuses everything it can
    before writing anything, so a rejected request leaves no job behind: a
    lesson the caller cannot see is 404, one they do not own is 403, and one
    already being processed is 409.

    At most `RATE_LIMIT_JOB_SUBMISSIONS` calls per window for one user, then
    429. Refused calls count as well: each one still costs a lesson lookup.
    """
    await rate_limit.check(str(current_user.id))
    job = await use_case.execute(lesson_id, current_user.id)

    # Where to look next, which is what 202 is supposed to tell a client.
    response.headers["Location"] = f"/api/v1/jobs/{job.id}"
    return _response(job)


@router.get(
    "/{job_id}",
    response_model=JobResponse,
    summary="A job's durable state",
    responses={**NOT_FOUND_RESPONSE, **VALIDATION_RESPONSE},
)
async def read_job(
    job_id: UUID,
    current_user: CurrentUserDep,
    jobs: JobRepositoryDep,
) -> JobResponse:
    """Carries `status` and `version`, not `progress`.

    Progress lives in Redis and changes hundreds of times per job; it reaches
    the client through `GET /jobs/{id}/events`. Polling this endpoint for a
    percentage would read Redis on every request for a number that is stale by
    the time it arrives.

    Someone else's job is a 404, never a 403: a 403 would confirm the id
    exists. An admin may read any job (task 7.3).
    """
    # The owner is part of the lookup, not a check on the job afterwards, so another
    # user's row is never read. Reading it first would answer 500 for a corrupt row
    # where a missing id answers 404, and that difference tells the caller the id
    # exists: the one thing the 404 above is there to hide.
    job = (
        await jobs.find_by_id(job_id)
        if _is_admin(current_user)
        else await jobs.find_by_id_for_owner(job_id, current_user.id)
    )
    if job is None:
        raise JobNotFoundError("Job not found")
    return _response(job)
