"""SkipSentence use case."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from app.application.dto.practice_dto import SkipSentenceResultDTO
from app.domain.entities.attempt import Attempt, AttemptStatus
from app.domain.exceptions.errors import LessonNotFoundError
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
        sentence_index: int,
    ) -> SkipSentenceResultDTO:
        session = await self._session_repo.find_by_id(session_id)
        if session is None or session.user_id != user_id:
            raise SessionNotFoundError(f"Session {session_id} not found.")
        if session.finished_at is not None:
            raise SessionAlreadyFinishedError("Cannot skip sentence in a finished session.")
        if session.lesson_id is None:
            raise LessonNotFoundError("Lesson no longer exists.")

        await self._sentence_reader.ensure_lesson_readable(session.lesson_id, user_id)
        sentence = await self._sentence_reader.get_sentence(session.lesson_id, sentence_index)
        if sentence is None:
            raise SentenceNotFoundError(
                f"Sentence index {sentence_index} not found in session lesson."
            )

        attempt = Attempt(
            id=uuid4(),
            session_id=session.id,
            lesson_id=session.lesson_id,
            user_id=user_id,
            sentence_index=sentence.index,
            reference_text=sentence.text,
            typed_text="",
            score=0.0,
            strategy_name=session.strategy_name,
            status=AttemptStatus.SKIPPED,
            hints_used=session.hint_counts.get(sentence_index, 0),
            word_diff=[],
            cloze_indexes=[],
            created_at=datetime.now(UTC),
        )
        saved = await self._attempt_repo.save(attempt)

        return SkipSentenceResultDTO(
            attempt_id=saved.id,
            sentence_index=saved.sentence_index,
            score=saved.score,
            status=saved.status,
        )
