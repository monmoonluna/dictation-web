"""GetHint use case."""

from uuid import UUID

from app.application.dto.practice_dto import HintResultDTO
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
        sentence_id: UUID,
        level: int,
    ) -> HintResultDTO:
        session = await self._session_repo.find_by_id(session_id)
        if session is None or session.user_id != user_id:
            raise SessionNotFoundError(f"Session {session_id} not found.")
        if session.finished_at is not None:
            raise SessionAlreadyFinishedError("Cannot request hints on a finished session.")

        sentence = await self._sentence_reader.get_sentence(sentence_id)
        if sentence is None or sentence.lesson_id != session.lesson_id:
            raise SentenceNotFoundError(f"Sentence {sentence_id} not found in session lesson.")

        latest = await self._attempt_repo.find_latest_by_session_and_sentence(
            session_id, sentence_id
        )
        typed_text = latest.typed_text if latest is not None else ""
        hint = self._hint_service.build_hint(sentence.text, typed_text, level)

        updated_counts = dict(session.hint_counts)
        new_count = updated_counts.get(sentence_id, 0) + 1
        updated_counts[sentence_id] = new_count
        await self._session_repo.update(session.id, {"hint_counts": updated_counts})

        return HintResultDTO(level=hint.level, text=hint.text, hints_used=new_count)
