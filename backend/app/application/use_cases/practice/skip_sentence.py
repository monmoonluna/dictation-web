"""SkipSentence use case."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from app.application.dto.practice_dto import SkipSentenceResultDTO
from app.domain.entities.attempt import Attempt, AttemptStatus
from app.domain.exceptions.practice_errors import (
    SentenceNotFoundError,
    SessionAlreadyFinishedError,
    SessionNotFoundError,
)
from app.domain.ports.attempt_repository import AttemptRepository
from app.domain.ports.practice_session_repository import PracticeSessionRepository
from app.domain.ports.sentence_reader import SentenceReader


class SkipSentence:
    """Record a skipped sentence with score 0.0."""

    def __init__(
        self,
        session_repo: PracticeSessionRepository,
        attempt_repo: AttemptRepository,
        sentence_reader: SentenceReader,
    ) -> None:
        self._session_repo = session_repo
        self._attempt_repo = attempt_repo
        self._sentence_reader = sentence_reader

    async def execute(
        self,
        user_id: UUID,
        session_id: UUID,
        sentence_id: UUID,
    ) -> SkipSentenceResultDTO:
        session = await self._session_repo.find_by_id(session_id)
        if session is None or session.user_id != user_id:
            raise SessionNotFoundError(f"Session {session_id} not found.")
        if session.finished_at is not None:
            raise SessionAlreadyFinishedError("Cannot skip sentence in a finished session.")

        sentence = await self._sentence_reader.get_sentence(sentence_id)
        if sentence is None or sentence.lesson_id != session.lesson_id:
            raise SentenceNotFoundError(f"Sentence {sentence_id} not found in session lesson.")

        attempt = Attempt(
            id=uuid4(),
            session_id=session.id,
            user_id=user_id,
            sentence_id=sentence.id,
            reference_text=sentence.text,
            typed_text="",
            score=0.0,
            strategy_name=session.strategy_name,
            status=AttemptStatus.SKIPPED,
            hints_used=session.hint_counts.get(sentence_id, 0),
            word_diff=[],
            created_at=datetime.now(UTC),
        )
        saved = await self._attempt_repo.save(attempt)

        return SkipSentenceResultDTO(
            attempt_id=saved.id,
            sentence_id=saved.sentence_id,
            score=saved.score,
            status=saved.status,
        )
