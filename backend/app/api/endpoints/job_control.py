"""Retry, cancel and the progress stream of a job (api-contract.md 4.2, part C).

Someone else's job is always a 404. An admin may watch any job, but only its owner
retries or cancels it.
"""

from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.auth import CurrentUserDep
from app.api.dependencies.job_control import (
    CancelMediaJobDep,
    RetryMediaJobDep,
    StreamCapDep,
    WatchJobDep,
)
from app.api.dependencies.rate_limit import JobRateLimitDep, JobStreamRateLimitDep
from app.api.responses import ReleasingStreamingResponse
from app.api.schemas.errors import (
    AUTH_RESPONSES,
    NOT_FOUND_RESPONSE,
    RATE_LIMIT_RESPONSE,
    VALIDATION_RESPONSE,
    ErrorResponse,
)
from app.api.schemas.jobs import JobProgressEvent, JobResponse
from app.application.use_cases.watch_job import JobEvent
from app.domain.entities.job import Job
from app.domain.value_objects.role import Role
from app.infrastructure.database.session import get_db

router = APIRouter(prefix="/jobs", tags=["jobs"], responses={**AUTH_RESPONSES})


def _event_schema() -> dict[str, object]:
    """Written out, not `"model": ...`: that would declare the JSON errors as a stream too."""
    schema = JobProgressEvent.model_json_schema(ref_template="#/components/schemas/{model}")
    schema.pop("$defs", None)  # the enums are already components, through JobResponse
    return schema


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


@router.post(
    "/{job_id}/cancel",
    response_model=JobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Ask a job to stop",
    responses={
        **NOT_FOUND_RESPONSE,
        **VALIDATION_RESPONSE,
        409: {
            "model": ErrorResponse,
            "description": "The job already ended (code INVALID_JOB_TRANSITION)",
        },
    },
)
async def cancel_job(
    job_id: UUID, current_user: CurrentUserDep, use_case: CancelMediaJobDep
) -> JobResponse:
    """A waiting job is CANCELLED at once. A running one keeps its status with
    `cancel_requested: true` until the worker's next checkpoint. Repeating is accepted."""
    return _response(await use_case.execute(job_id, current_user.id))


@router.post(
    "/{job_id}/retry",
    response_model=JobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Run a failed job again",
    responses={
        **NOT_FOUND_RESPONSE,
        **RATE_LIMIT_RESPONSE,
        **VALIDATION_RESPONSE,
        409: {
            "model": ErrorResponse,
            "description": (
                "The lesson already has a job in progress (code JOB_ALREADY_RUNNING), or "
                "this job cannot be retried (code INVALID_JOB_TRANSITION)"
            ),
        },
        503: {
            "model": ErrorResponse,
            "description": (
                "The queue could not be reached (code QUEUE_UNAVAILABLE). The new attempt "
                "is recorded as FAILED/TRANSIENT and the lesson as `failed`."
            ),
        },
    },
)
async def retry_job(
    job_id: UUID,
    current_user: CurrentUserDep,
    use_case: RetryMediaJobDep,
    rate_limit: JobRateLimitDep,
    response: Response,
) -> JobResponse:
    """Only a TRANSIENT failure with attempts left, while the lesson is `failed`.

    Counted together with `POST /lessons/{id}/jobs`, then 429."""
    await rate_limit.check(str(current_user.id))
    job = await use_case.execute(job_id, current_user.id)
    response.headers["Location"] = f"/api/v1/jobs/{job.id}"
    return _response(job)


@router.get(
    "/{job_id}/events",
    response_class=StreamingResponse,
    summary="Follow a job's progress (Server-Sent Events)",
    responses={
        200: {
            "content": {"text/event-stream": {"schema": _event_schema()}},
            "description": "A stream; each event's `data:` is one JobProgressEvent",
        },
        **NOT_FOUND_RESPONSE,
        **RATE_LIMIT_RESPONSE,
        **VALIDATION_RESPONSE,
    },
)
async def job_events(
    job_id: UUID,
    current_user: CurrentUserDep,
    watch: WatchJobDep,
    rate_limit: JobStreamRateLimitDep,
    cap: StreamCapDep,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> StreamingResponse:
    """A snapshot first, then every change. Ends with the job, or after ten minutes.

    At most `RATE_LIMIT_JOB_STREAMS` opens per window and
    `RATE_LIMIT_JOB_STREAMS_CONCURRENT` streams open at once for one user, then 429."""
    await rate_limit.check(str(current_user.id))
    user_id, is_admin = current_user.id, current_user.role is Role.ADMIN
    # The session the token check used (one per request). FastAPI closes it only after
    # the response, so an open stream would keep a pooled connection.
    await session.close()
    current = await watch.snapshot(job_id, user_id, is_admin)  # 404 before the stream

    lease = await cap.open(str(user_id))  # after the 404: an unknown job takes no slot
    keep_going = None if lease is None else lease.keep

    async def frames() -> AsyncIterator[str]:
        async for event in watch.follow(current, user_id, is_admin, keep_going):
            yield ": keep-alive\n\n" if event is None else _frame(event)

    async def close() -> None:
        if lease is not None:
            await lease.release()

    return ReleasingStreamingResponse(
        frames(),
        on_close=close,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _frame(event: JobEvent) -> str:
    job = event.job
    data = JobProgressEvent(
        job_id=job.id,
        lesson_id=job.lesson_id,
        status=job.status,
        progress=event.percent,
        message=event.message,
        error=job.error,
        error_kind=job.error_kind,
        seq=event.seq,
        version=job.version,
        updated_at=job.updated_at,
    )
    return f"id: {event.seq}\ndata: {data.model_dump_json()}\n\n"
