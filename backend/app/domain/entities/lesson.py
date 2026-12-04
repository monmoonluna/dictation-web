"""Lesson entity: a piece of media plus the sentences transcribed from it.

Plain Python on purpose: no SQLAlchemy here. The repository translates
between this entity and `LessonModel`, which is what keeps the domain
independent of the database.

The status transitions live here rather than in the worker, so there is one
place that decides what "ready" means.
"""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from app.domain.entities.sentence import Sentence
from app.domain.exceptions import InvalidLessonError
from app.domain.value_objects.lesson_level import LessonLevel
from app.domain.value_objects.lesson_status import LessonStatus
from app.domain.value_objects.lesson_visibility import LessonVisibility
from app.domain.value_objects.source_type import SourceType

MAX_TAGS = 10


def _coerce_source_type(value: SourceType | str) -> SourceType:
    if isinstance(value, SourceType):
        return value
    try:
        return SourceType(value)
    except ValueError as exc:
        allowed = ", ".join(member.value for member in SourceType)
        raise InvalidLessonError(f"Unsupported source_type '{value}'. Allowed: {allowed}") from exc


@dataclass
class Lesson:
    """Fields without a default come first: a dataclass requires that order.

    `source_type` is typed narrowly as `SourceType` so every constructed entity
    guarantees a valid enum member; `__post_init__` still coerces raw strings
    (e.g. from the repository) into `SourceType` or raises `InvalidLessonError`.
    """

    id: uuid.UUID
    owner_id: uuid.UUID
    title: str
    source_type: SourceType
    media_path: str
    language: str
    duration_seconds: float = 0.0
    status: LessonStatus = LessonStatus.DRAFT
    error_message: str | None = None
    visibility: LessonVisibility = LessonVisibility.PRIVATE
    level: LessonLevel | None = None
    tags: list[str] = field(default_factory=list)
    sentences: list[Sentence] = field(default_factory=list)
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def __post_init__(self) -> None:
        if not self.title.strip():
            raise InvalidLessonError("A lesson needs a title")
        if self.duration_seconds < 0:
            raise InvalidLessonError("Duration cannot be negative")
        self.source_type = _coerce_source_type(self.source_type)

    @classmethod
    def create(
        cls,
        owner_id: uuid.UUID,
        title: str,
        source_type: SourceType | str,
        media_path: str,
        language: str,
        duration_seconds: float = 0.0,
    ) -> "Lesson":
        """Create a brand new lesson. The id is assigned by the domain, not the DB."""
        return cls(
            id=uuid.uuid4(),
            owner_id=owner_id,
            title=title,
            source_type=_coerce_source_type(source_type),
            media_path=media_path,
            language=language,
            duration_seconds=duration_seconds,
        )

    @property
    def is_ready(self) -> bool:
        return self.status is LessonStatus.READY

    @property
    def is_public(self) -> bool:
        return self.visibility is LessonVisibility.PUBLIC

    def is_owned_by(self, user_id: uuid.UUID) -> bool:
        return self.owner_id == user_id

    def is_readable_by(self, user_id: uuid.UUID, is_admin: bool = False) -> bool:
        """Who may read this lesson.

        The caller turns a False here into a 404, never a 403: a 403 would
        confirm that the id exists.
        """
        return is_admin or self.is_owned_by(user_id) or self.is_public

    def rename(self, title: str) -> None:
        if not title.strip():
            raise InvalidLessonError("A lesson needs a title")
        self.title = title
        self._touch()

    def set_tags(self, tags: list[str]) -> None:
        """Trimmed, de-duplicated, order kept, empties dropped."""
        cleaned: list[str] = []
        for tag in tags:
            value = tag.strip()
            if value and value not in cleaned:
                cleaned.append(value)
        if len(cleaned) > MAX_TAGS:
            raise InvalidLessonError(f"A lesson can carry at most {MAX_TAGS} tags")
        self.tags = cleaned
        self._touch()

    def set_level(self, level: LessonLevel | None) -> None:
        self.level = level
        self._touch()

    def publish(self, needs_review: bool = True) -> None:
        """A lesson can only be shared once it actually has sentences."""
        if not self.is_ready:
            raise InvalidLessonError("Only a ready lesson can be published")
        self.visibility = (
            LessonVisibility.PENDING_REVIEW if needs_review else LessonVisibility.PUBLIC
        )
        self._touch()

    def approve(self) -> None:
        """Admin only: task 7.2."""
        if self.visibility is not LessonVisibility.PENDING_REVIEW:
            raise InvalidLessonError("This lesson is not waiting for review")
        self.visibility = LessonVisibility.PUBLIC
        self._touch()

    def unpublish(self) -> None:
        self.visibility = LessonVisibility.PRIVATE
        self._touch()

    def mark_processing(self) -> None:
        """Called when the transcription job is queued."""
        if self.status is LessonStatus.PROCESSING:
            raise InvalidLessonError("This lesson is already being processed")
        self.status = LessonStatus.PROCESSING
        self.error_message = None
        self._touch()

    def attach_sentences(self, sentences: list[Sentence], duration_seconds: float) -> None:
        """Store the transcript and move the lesson to READY."""
        if not sentences:
            raise InvalidLessonError("A ready lesson needs at least one sentence")

        ordered = sorted(sentences, key=lambda sentence: sentence.index)
        expected = list(range(len(ordered)))
        if [sentence.index for sentence in ordered] != expected:
            raise InvalidLessonError("Sentence indexes must run 0..n-1 without gaps")

        self.sentences = ordered
        self.duration_seconds = duration_seconds
        self.status = LessonStatus.READY
        self.error_message = None
        self._touch()

    def mark_failed(self, reason: str) -> None:
        """Keep the reason: without it the user only sees a lesson stuck forever."""
        self.status = LessonStatus.FAILED
        self.error_message = reason
        self._touch()

    def _touch(self) -> None:
        self.updated_at = datetime.now(UTC)
