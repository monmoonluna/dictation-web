"""Port for reading lesson sentences without coupling to the lesson module."""

from abc import ABC, abstractmethod
from uuid import UUID

from app.domain.value_objects.reference_sentence import ReferenceSentence


class SentenceReader(ABC):
    """Read-only port to fetch reference sentences for practice."""

    @abstractmethod
    async def get_sentence(self, lesson_id: UUID, index: int) -> ReferenceSentence | None:
        """Return a single sentence by `(lesson_id, index)`, or None if not found."""

    @abstractmethod
    async def list_by_lesson(self, lesson_id: UUID) -> list[ReferenceSentence]:
        """Return ordered sentences belonging to a lesson."""
