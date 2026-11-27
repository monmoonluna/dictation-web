"""Repository port for PracticeSession entities."""

from uuid import UUID

from app.domain.entities.practice_session import PracticeSession
from app.domain.ports.repository import BaseRepository


class PracticeSessionRepository(BaseRepository[PracticeSession, UUID]):
    """Persistence contract for practice sessions."""
