"""Repository port for PracticeSession entities."""

from abc import abstractmethod
from datetime import datetime
from uuid import UUID

from app.domain.entities.practice_session import PracticeSession
from app.domain.ports.repository import BaseRepository


class PracticeSessionRepository(BaseRepository[PracticeSession, UUID]):
    """Persistence contract for dictation practice sessions."""

    @abstractmethod
    async def finish_if_active(
        self,
        session_id: UUID,
        finished_at: datetime,
        total_score: float,
    ) -> PracticeSession | None:
        """Atomically mark an unfinished session as finished, or return None if already finished."""

    @abstractmethod
    async def increment_hint(self, session_id: UUID, sentence_index: int) -> int:
        """Atomically increment hint count for `sentence_index` and return the new count."""
