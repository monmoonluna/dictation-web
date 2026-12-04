"""Facade for retrieving lesson practice results."""

from uuid import UUID

from app.application.dto.practice_dto import SessionResultDTO
from app.application.use_cases.practice.get_session_result import GetSessionResult
from app.domain.ports.attempt_repository import AttemptRepository
from app.domain.ports.practice_session_repository import PracticeSessionRepository
from app.domain.ports.sentence_reader import SentenceReader


class LessonFacade:
    """Single entry point for lesson result queries."""

    def __init__(
        self,
        session_repo: PracticeSessionRepository,
        attempt_repo: AttemptRepository,
        sentence_reader: SentenceReader,
    ) -> None:
        self._get_result = GetSessionResult(session_repo, attempt_repo, sentence_reader)

    async def get_result(self, user_id: UUID, session_id: UUID) -> SessionResultDTO:
        return await self._get_result.execute(user_id=user_id, session_id=session_id)
