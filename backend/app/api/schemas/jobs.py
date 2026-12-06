"""Response bodies for processing jobs.

Shape follows `docs/api-contract.md` section 4.2. Two fields exist for the
frontend rather than for us:

- `version` lets the client order Server-Sent Events by `(version, seq)`.
  Without the starting value from this response it has no baseline, so a late
  event could overwrite a newer one.
- `status` is UPPER CASE while `lesson.status` is lower case. That is a known
  wart, recorded in the contract: C and E both wrote the job states from
  `PLAN_Dictation_App.md` and renaming them now costs more than it saves. A
  client must not compare the two with one shared helper.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel

from app.domain.value_objects.job_error_kind import JobErrorKind
from app.domain.value_objects.job_status import JobStatus


class JobProgressEvent(BaseModel):
    """The `data:` of one Server-Sent Event (`GET /jobs/{id}/events`)."""

    job_id: UUID
    lesson_id: UUID
    status: JobStatus
    progress: int
    message: str | None
    error: str | None
    error_kind: JobErrorKind | None
    seq: int
    version: int
    updated_at: datetime


class JobResponse(BaseModel):
    job_id: UUID
    lesson_id: UUID
    status: JobStatus
    attempt: int
    max_attempts: int
    version: int
    error: str | None
    error_kind: JobErrorKind | None
    cancel_requested: bool
    created_at: datetime
    updated_at: datetime

    model_config = {
        "json_schema_extra": {
            "example": {
                "job_id": "0f2b1c54-2f1e-4f3a-9d6a-1d1b2c3d4e5f",
                "lesson_id": "7c9e6679-7425-40de-944b-e07fc1f90ae7",
                "status": "PENDING",
                "attempt": 1,
                "max_attempts": 3,
                "version": 1,
                "error": None,
                "error_kind": None,
                "cancel_requested": False,
                "created_at": "2026-12-02T03:00:00Z",
                "updated_at": "2026-12-02T03:00:00Z",
            }
        }
    }
