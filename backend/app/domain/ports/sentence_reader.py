"""Port for reading lesson sentences without coupling to the lesson module."""

from abc import ABC, abstractmethod
from uuid import UUID

from app.domain.value_objects.reference_sentence import ReferenceSentence


class SentenceReader(ABC):
    """Read-only port to fetch reference sentences for practice."""

    @abstractmethod
    async def ensure_lesson_readable(self, lesson_id: UUID, user_id: UUID) -> None:
        """Raise LessonNotFoundError if `lesson_id` is missing or unreadable by `user_id`."""

    @abstractmethod
    async def get_sentence(self, lesson_id: UUID, index: int) -> ReferenceSentence | None:
        """Return a single sentence by `(lesson_id, index)`, or None if not found."""

    @abstractmethod
    async def list_by_lesson(self, lesson_id: UUID) -> list[ReferenceSentence]:
        """Return ordered sentences belonging to a lesson."""
