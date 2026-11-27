"""StartSession use case."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from app.application.dto.practice_dto import SentencePromptDTO, StartSessionResultDTO
from app.domain.entities.practice_session import PracticeMode, PracticeSession
from app.domain.exceptions.practice_errors import LessonEmptyError, ModeNotSupportedError
from app.domain.ports.practice_session_repository import PracticeSessionRepository
from app.domain.ports.sentence_reader import SentenceReader
from app.domain.services.scoring import ScoringStrategyRegistry


class StartSession:
    """Initialize a new dictation practice session for a lesson."""

    def __init__(
        self,
        session_repo: PracticeSessionRepository,
        sentence_reader: SentenceReader,
    ) -> None:
        self._session_repo = session_repo
        self._sentence_reader = sentence_reader

    async def execute(
        self,
        user_id: UUID,
        lesson_id: UUID,
        mode: str = PracticeMode.FULL.value,
        strategy_name: str = "word_by_word",
        difficulty: str | None = None,
    ) -> StartSessionResultDTO:
        if mode != PracticeMode.FULL.value:
            raise ModeNotSupportedError(f"Practice mode '{mode}' is not supported yet.")

        # Validate strategy exists before creating session.
        ScoringStrategyRegistry.create(strategy_name)

        sentences = await self._sentence_reader.list_by_lesson(lesson_id)
        if not sentences:
            raise LessonEmptyError(f"Lesson {lesson_id} has no sentences.")

        session = PracticeSession(
            id=uuid4(),
            user_id=user_id,
            lesson_id=lesson_id,
            mode=PracticeMode.FULL,
            strategy_name=strategy_name,
            difficulty=difficulty,
            started_at=datetime.now(UTC),
        )
        saved = await self._session_repo.save(session)

        return StartSessionResultDTO(
            session_id=saved.id,
            lesson_id=saved.lesson_id,
            mode=saved.mode,
            strategy=saved.strategy_name,
            started_at=saved.started_at,
            sentences=[
                SentencePromptDTO(
                    id=s.id,
                    start_seconds=s.start_seconds,
                    end_seconds=s.end_seconds,
                )
                for s in sentences
            ],
        )
