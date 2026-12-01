"""GetHint use case."""

from uuid import UUID

from app.application.dto.practice_dto import HintResultDTO
from app.domain.exceptions.errors import LessonNotFoundError
from app.domain.exceptions.practice_errors import (
    SentenceNotFoundError,
    SessionAlreadyFinishedError,
    SessionNotFoundError,
)
from app.domain.ports.attempt_repository import AttemptRepository
from app.domain.ports.practice_session_repository import PracticeSessionRepository
from app.domain.ports.sentence_reader import SentenceReader
from app.domain.services.hint_service import HintService


class GetHint:
    """Generate a hint and increment hints_used counter for the sentence."""

    def __init__(
        self,
        session_repo: PracticeSessionRepository,
        attempt_repo: AttemptRepository,
        sentence_reader: SentenceReader,
        hint_service: HintService | None = None,
    ) -> None:
        self._session_repo = session_repo
        self._attempt_repo = attempt_repo
        self._sentence_reader = sentence_reader
        self._hint_service = hint_service or HintService()

    async def execute(
        self,
        user_id: UUID,
        session_id: UUID,
        sentence_index: int,
        level: int,
    ) -> HintResultDTO:
        session = await self._session_repo.find_by_id(session_id)
        if session is None or session.user_id != user_id:
            raise SessionNotFoundError(f"Session {session_id} not found.")
        if session.finished_at is not None:
            raise SessionAlreadyFinishedError("Cannot request hints on a finished session.")
        if session.lesson_id is None:
            raise LessonNotFoundError("Lesson no longer exists.")

        await self._sentence_reader.ensure_lesson_readable(session.lesson_id, user_id)
        sentence = await self._sentence_reader.get_sentence(session.lesson_id, sentence_index)
        if sentence is None:
            raise SentenceNotFoundError(
                f"Sentence index {sentence_index} not found in session lesson."
            )

        latest = await self._attempt_repo.find_latest_by_session_and_sentence(
            session_id, sentence_index
        )
        typed_text = latest.typed_text if latest is not None else ""
        hint = self._hint_service.build_hint(sentence.text, typed_text, level)

        new_count = await self._session_repo.increment_hint(session.id, sentence_index)

        return HintResultDTO(level=hint.level, text=hint.text, hints_used=new_count)
