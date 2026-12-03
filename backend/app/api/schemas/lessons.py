"""Request and response bodies for the lesson endpoints.

Shapes follow `docs/api-contract.md`: `level` (not `difficulty`), `visibility`
(not `is_public`), no `content` field, and the list response carries
`sentence_count` rather than every sentence.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field

from app.domain.entities.lesson import MAX_TAGS
from app.domain.repositories.lesson_repository import DEFAULT_LIMIT, MAX_LIMIT
from app.domain.value_objects.lesson_level import LessonLevel
from app.domain.value_objects.lesson_status import LessonStatus
from app.domain.value_objects.lesson_visibility import LessonVisibility
from app.domain.value_objects.source_type import SourceType

MAX_TITLE_LENGTH = 200


class SentenceResponse(BaseModel):
    """No `id`: a sentence is identified by `(lesson_id, index)`."""

    index: int
    text: str
    start_seconds: float
    end_seconds: float


class LessonSummaryResponse(BaseModel):
    id: UUID
    owner_id: UUID
    title: str
    source_type: SourceType
    language: str
    status: LessonStatus
    visibility: LessonVisibility
    level: LessonLevel | None
    tags: list[str]
    duration_seconds: float
    sentence_count: int
    created_at: datetime
    updated_at: datetime


class LessonDetailResponse(LessonSummaryResponse):
    media_path: str
    error_message: str | None
    sentences: list[SentenceResponse]


class LessonPageResponse(BaseModel):
    """`limit`/`offset`, not `page`/`pageSize` — see contract section 3.3."""

    items: list[LessonSummaryResponse]
    total: int
    limit: int
    offset: int


class CreateLessonRequest(BaseModel):
    title: str = Field(min_length=1, max_length=MAX_TITLE_LENGTH)
    source_type: SourceType
    media_path: str
    language: str = Field(default="en", max_length=10)
    level: LessonLevel | None = None
    tags: list[str] = Field(default_factory=list, max_length=MAX_TAGS)


class UpdateLessonRequest(BaseModel):
    """Only what a user owns the right to change.

    `source_type`, `media_path`, `status` and `duration_seconds` are set by the
    ingestion pipeline, never by a PATCH, so they are absent on purpose.
    """

    title: str | None = Field(default=None, min_length=1, max_length=MAX_TITLE_LENGTH)
    level: LessonLevel | None = None
    tags: list[str] | None = Field(default=None, max_length=MAX_TAGS)


class SetVisibilityRequest(BaseModel):
    visibility: LessonVisibility


class ListLessonsQuery(BaseModel):
    """Query string, not a body: a GET with a body is not cacheable and most
    HTTP clients will not send one."""

    q: str | None = Field(default=None, max_length=200)
    status: LessonStatus | None = None
    level: LessonLevel | None = None
    tags: str | None = Field(default=None, description="Comma-separated")
    limit: int = Field(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT)
    offset: int = Field(default=0, ge=0)

    @property
    def tag_tuple(self) -> tuple[str, ...]:
        if not self.tags:
            return ()
        return tuple(tag.strip() for tag in self.tags.split(",") if tag.strip())
