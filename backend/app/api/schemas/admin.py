"""Request and response bodies for the admin endpoints.

Shapes follow `docs/api-contract.md` section 4.4. Every listing answers
`{items, total, limit, offset}` like the lesson library (section 3.3), so the
client pages all of them with one helper.
"""

from typing import Self
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.api.schemas.auth import UserResponse
from app.api.schemas.jobs import JobResponse
from app.api.schemas.lessons import ListLessonsQuery
from app.api.schemas.validation import Offset
from app.domain.repositories.lesson_repository import DEFAULT_LIMIT, MAX_LIMIT
from app.domain.value_objects.lesson_visibility import LessonVisibility
from app.domain.value_objects.role import Role


class AdminPageQuery(BaseModel):
    limit: int = Field(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT)
    offset: Offset = 0


class UserPageResponse(BaseModel):
    items: list[UserResponse]
    total: int
    limit: int
    offset: int


class UpdateUserRequest(BaseModel):
    """Lock or unlock an account, change its role, or both.

    A field left out, or sent as null, is left alone: neither can be cleared.
    """

    is_active: bool | None = None
    role: Role | None = None

    @model_validator(mode="after")
    def _needs_something_to_change(self) -> Self:
        if self.is_active is None and self.role is None:
            # A 200 for a body that changes nothing would hide a client that
            # misspelled a field name.
            raise ValueError("send is_active, role, or both")
        return self


class AdminLessonsQuery(ListLessonsQuery):
    """The library filters plus `visibility`. The review queue is
    `visibility=pending_review`; without it, lessons of every visibility."""

    visibility: LessonVisibility | None = None


class AdminJobsQuery(AdminPageQuery):
    stalled: bool = Field(default=False, description="Only jobs that stopped making progress")


class AdminJobResponse(JobResponse):
    """A job as `GET /jobs/{id}` sends it, plus what an operator needs to
    recognise it without two more requests per row."""

    lesson_title: str | None
    owner_email: str | None
    is_stalled: bool

    model_config = {
        "json_schema_extra": {
            "example": {
                "job_id": "0f2b1c54-2f1e-4f3a-9d6a-1d1b2c3d4e5f",
                "lesson_id": "7c9e6679-7425-40de-944b-e07fc1f90ae7",
                "status": "TRANSCRIBING",
                "attempt": 1,
                "max_attempts": 3,
                "version": 3,
                "error": None,
                "error_kind": None,
                "cancel_requested": False,
                "created_at": "2026-12-02T03:00:00Z",
                "updated_at": "2026-12-02T03:01:10Z",
                "lesson_title": "Weather report",
                "owner_email": "someone@example.com",
                "is_stalled": True,
            }
        }
    }


class AdminJobPageResponse(BaseModel):
    items: list[AdminJobResponse]
    total: int
    limit: int
    offset: int
    unreadable_job_ids: list[UUID] = Field(
        default_factory=list,
        description=(
            "Jobs of this page whose stored row is corrupt and could not be loaded. "
            "They count towards `total` but are not in `items`."
        ),
    )
