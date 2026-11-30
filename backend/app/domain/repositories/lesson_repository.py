"""Lesson persistence contract.

Extends the shared BaseRepository port, so there is exactly one CRUD
contract in the project.
"""

from abc import abstractmethod
from uuid import UUID

from app.domain.entities.lesson import Lesson
from app.domain.entities.sentence import Sentence
from app.domain.ports.repository import BaseRepository


class LessonRepository(BaseRepository[Lesson, UUID]):
    @abstractmethod
    async def find_by_owner(self, owner_id: UUID) -> list[Lesson]:
        """Every lesson belonging to this user, newest first."""

    @abstractmethod
    async def replace_sentences(self, lesson_id: UUID, sentences: list[Sentence]) -> Lesson:
        """Swap the whole transcript in one go, after a re-transcription."""
