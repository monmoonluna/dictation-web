"""Repository port for Attempt entities."""

from abc import abstractmethod
from uuid import UUID

from app.domain.entities.attempt import Attempt
from app.domain.ports.repository import BaseRepository


class AttemptRepository(BaseRepository[Attempt, UUID]):
    """Persistence contract for learner sentence attempts."""

    @abstractmethod
    async def list_by_lesson(
        self,
        user_id: UUID,
        lesson_id: UUID,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[Attempt], int]:
        """Return paginated `(attempts, total)` by `user_id` for `lesson_id`."""

    @abstractmethod
    async def list_by_session(self, session_id: UUID) -> list[Attempt]:
        """Return all attempts belonging to a session ordered by creation time."""

    @abstractmethod
    async def find_latest_by_session_and_sentence(
        self,
        session_id: UUID,
        sentence_index: int,
    ) -> Attempt | None:
        """Return the most recent attempt for a sentence index within a session."""
