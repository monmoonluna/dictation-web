"""ListLessonAttempts use case."""

from uuid import UUID

from app.application.dto.practice_dto import LessonAttemptItemDTO, LessonAttemptsResultDTO
from app.domain.ports.attempt_repository import AttemptRepository
from app.domain.ports.sentence_reader import SentenceReader


class ListLessonAttempts:
    """List the caller's attempt history for a specific lesson."""

    def __init__(
        self,
        attempt_repo: AttemptRepository,
        sentence_reader: SentenceReader,
    ) -> None:
        self._attempt_repo = attempt_repo
        self._sentence_reader = sentence_reader

    async def execute(
        self,
        user_id: UUID,
        lesson_id: UUID,
        limit: int = 20,
        offset: int = 0,
    ) -> LessonAttemptsResultDTO:
        await self._sentence_reader.ensure_lesson_readable(lesson_id, user_id)

        attempts, total = await self._attempt_repo.list_by_lesson(
            user_id=user_id,
            lesson_id=lesson_id,
            limit=limit,
            offset=offset,
        )
        return LessonAttemptsResultDTO(
            lesson_id=lesson_id,
            attempts=[
                LessonAttemptItemDTO(
                    attempt_id=a.id,
                    session_id=a.session_id,
                    sentence_index=a.sentence_index,
                    typed_text=a.typed_text,
                    score=a.score,
                    score_percent=round(a.score * 100),
                    strategy=a.strategy_name,
                    status=a.status,
                    word_diff=a.word_diff,
                    cloze_indexes=a.cloze_indexes,
                    hints_used=a.hints_used,
                    created_at=a.created_at,
                )
                for a in attempts
            ],
            total=total,
            limit=limit,
            offset=offset,
        )
