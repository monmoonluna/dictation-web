"""Request and response bodies for the lesson endpoints.

Shapes follow `docs/api-contract.md`: `level` (not `difficulty`), `visibility`
(not `is_public`), no `content` field, and the list response carries
`sentence_count` rather than every sentence.
"""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.api.schemas.validation import (
    LanguageText,
    MediaPathText,
    NoNul,
    Offset,
    SearchText,
    TagText,
)
from app.domain.entities.lesson import MAX_TAGS
from app.domain.exceptions import InvalidMediaError
from app.domain.repositories.lesson_repository import DEFAULT_LIMIT, MAX_LIMIT
from app.domain.services.media_source_guard import validate_remote_media_url
from app.domain.value_objects.lesson_level import LessonLevel
from app.domain.value_objects.lesson_status import LessonStatus
from app.domain.value_objects.lesson_visibility import LessonVisibility
from app.domain.value_objects.source_type import SourceType

MAX_TITLE_LENGTH = 200

TitleText = Annotated[str, Field(min_length=1, max_length=MAX_TITLE_LENGTH), NoNul]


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
    audio_url: str | None = None
    """Where to fetch this lesson's audio, or null when there is none to fetch.

    A relative path, not an absolute URL: the caller must send it through the
    same authenticated client it used for this response (contract section 4.1),
    so it is useless pasted into an address bar -- which is the point, since a
    private lesson's audio must not be reachable without a token.

    Null for a `youtube` or `podcast` lesson: the worker keeps none of the media
    it streams, so there is nothing stored to serve. The frontend reads null as
    "fall back to the speech-clock engine" rather than fetching and failing.
    """


class LessonPageResponse(BaseModel):
    """`limit`/`offset`, not `page`/`pageSize` — see contract section 3.3."""

    items: list[LessonSummaryResponse]
    total: int
    limit: int
    offset: int


class CreateLessonRequest(BaseModel):
    title: TitleText
    source_type: SourceType
    # Bounded like the column: a 5000-character path used to reach Postgres
    # and fail there with a 500.
    media_path: MediaPathText
    language: LanguageText = "en"
    level: LessonLevel | None = None
    tags: list[TagText] = Field(default_factory=list, max_length=MAX_TAGS)

    @model_validator(mode="after")
    def _media_source_is_safe(self) -> "CreateLessonRequest":
        """Issue #49: the client names a public URL, never a server file.

        A `local_file` path is always issued by the server on upload. Taking it
        from the JSON body would let a caller point a lesson at someone else's
        file, so `local_file` lessons are permanently refused here and must be
        created through `POST /lessons/upload`.
        """
        if self.source_type is SourceType.LOCAL_FILE:
            raise ValueError(
                "local_file lessons cannot be created via POST /lessons because "
                "media_path is issued by the server; use POST /lessons/upload instead"
            )
        try:
            validate_remote_media_url(self.media_path)
        except InvalidMediaError as error:
            raise ValueError(str(error)) from error
        return self


class UpdateLessonRequest(BaseModel):
    """Only what a user owns the right to change.

    `source_type`, `media_path`, `status` and `duration_seconds` are set by the
    ingestion pipeline, never by a PATCH, so they are absent on purpose.
    """

    title: TitleText | None = None
    level: LessonLevel | None = None
    tags: list[TagText] | None = Field(default=None, max_length=MAX_TAGS)


class SetVisibilityRequest(BaseModel):
    visibility: LessonVisibility


class ListLessonsQuery(BaseModel):
    """Query string, not a body: a GET with a body is not cacheable and most
    HTTP clients will not send one."""

    q: SearchText | None = None
    status: LessonStatus | None = None
    level: LessonLevel | None = None
    tags: SearchText | None = Field(default=None, description="Comma-separated")
    limit: int = Field(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT)
    # An offset past `bigint` is not a huge page, it is a failed query.
    offset: Offset = 0

    @property
    def tag_tuple(self) -> tuple[str, ...]:
        if not self.tags:
            return ()
        return tuple(tag.strip() for tag in self.tags.split(",") if tag.strip())
