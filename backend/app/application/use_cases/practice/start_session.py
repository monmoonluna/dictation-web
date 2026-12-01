"""StartSession use case."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from app.application.dto.practice_dto import SentencePromptDTO, StartSessionResultDTO
from app.domain.entities.practice_session import PracticeMode, PracticeSession
from app.domain.exceptions.practice_errors import LessonEmptyError, ModeNotSupportedError
from app.domain.ports.practice_session_repository import PracticeSessionRepository
from app.domain.ports.sentence_reader import SentenceReader
from app.domain.services.cloze import compute_cloze_indexes
from app.domain.services.scoring import ScoringStrategyRegistry
from app.domain.services.text_normalizer import TextNormalizer


class StartSession:
    """Initialize a new dictation practice session for a lesson."""

    def __init__(
        self,
        session_repo: PracticeSessionRepository,
        sentence_reader: SentenceReader,
        normalizer: TextNormalizer | None = None,
    ) -> None:
        self._session_repo = session_repo
        self._sentence_reader = sentence_reader
        self._normalizer = normalizer or TextNormalizer()

    async def execute(
        self,
        user_id: UUID,
        lesson_id: UUID,
        mode: str = PracticeMode.FULL.value,
        strategy_name: str = "word_by_word",
        difficulty: str | None = None,
    ) -> StartSessionResultDTO:
        try:
            practice_mode = PracticeMode(mode)
        except ValueError as exc:
            raise ModeNotSupportedError(f"Practice mode '{mode}' is not supported.") from exc

        # Validate strategy exists before creating session.
        ScoringStrategyRegistry.create(strategy_name)

        sentences = await self._sentence_reader.list_by_lesson(lesson_id)
        if not sentences:
            raise LessonEmptyError(f"Lesson {lesson_id} has no sentences.")

        session = PracticeSession(
            id=uuid4(),
            user_id=user_id,
            lesson_id=lesson_id,
            mode=practice_mode,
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
                    index=s.index,
                    start_seconds=s.start_seconds,
                    end_seconds=s.end_seconds,
                    cloze_indexes=compute_cloze_indexes(
                        self._normalizer.tokenize(s.text),
                        practice_mode,
                        difficulty,
                    ),
                )
                for s in sentences
            ],
        )
