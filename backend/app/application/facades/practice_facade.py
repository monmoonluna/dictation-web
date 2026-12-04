"""Facade pattern: simplifies controller interaction with practice use cases."""

from uuid import UUID

from app.application.dto.practice_dto import (
    HintResultDTO,
    LessonAttemptsResultDTO,
    SessionResultDTO,
    SkipSentenceResultDTO,
    StartSessionResultDTO,
    SubmitAttemptResultDTO,
)
from app.application.use_cases.practice.finish_session import FinishSession
from app.application.use_cases.practice.get_hint import GetHint
from app.application.use_cases.practice.list_lesson_attempts import ListLessonAttempts
from app.application.use_cases.practice.skip_sentence import SkipSentence
from app.application.use_cases.practice.start_session import StartSession
from app.application.use_cases.practice.submit_attempt import SubmitAttempt
from app.domain.entities.practice_session import PracticeMode
from app.domain.ports.attempt_repository import AttemptRepository
from app.domain.ports.practice_session_repository import PracticeSessionRepository
from app.domain.ports.sentence_reader import SentenceReader


class PracticeFacade:
    """Single entry point coordinating all dictation practice operations."""

    def __init__(
        self,
        session_repo: PracticeSessionRepository,
        attempt_repo: AttemptRepository,
        sentence_reader: SentenceReader,
    ) -> None:
        self._start = StartSession(session_repo, sentence_reader)
        self._submit = SubmitAttempt(session_repo, attempt_repo, sentence_reader)
        self._skip = SkipSentence(session_repo, attempt_repo, sentence_reader)
        self._hint = GetHint(session_repo, attempt_repo, sentence_reader)
        self._finish = FinishSession(session_repo, attempt_repo, sentence_reader)
        self._list_lesson_attempts = ListLessonAttempts(attempt_repo, sentence_reader)

    async def start(
        self,
        user_id: UUID,
        lesson_id: UUID,
        mode: str = PracticeMode.FULL.value,
        strategy_name: str = "word_by_word",
        difficulty: str | None = None,
    ) -> StartSessionResultDTO:
        return await self._start.execute(
            user_id=user_id,
            lesson_id=lesson_id,
            mode=mode,
            strategy_name=strategy_name,
            difficulty=difficulty,
        )

    async def submit(
        self,
        user_id: UUID,
        session_id: UUID,
        sentence_index: int,
        typed_text: str,
    ) -> SubmitAttemptResultDTO:
        return await self._submit.execute(
            user_id=user_id,
            session_id=session_id,
            sentence_index=sentence_index,
            typed_text=typed_text,
        )

    async def submit_for_lesson(
        self,
        user_id: UUID,
        lesson_id: UUID,
        sentence_index: int,
        typed_text: str,
        mode: str = PracticeMode.FULL.value,
        strategy_name: str = "word_by_word",
        difficulty: str | None = None,
        session_id: UUID | None = None,
    ) -> SubmitAttemptResultDTO:
        return await self._submit.execute(
            user_id=user_id,
            lesson_id=lesson_id,
            sentence_index=sentence_index,
            typed_text=typed_text,
            mode=mode,
            strategy_name=strategy_name,
            difficulty=difficulty,
            session_id=session_id,
        )

    async def list_lesson_attempts(
        self,
        user_id: UUID,
        lesson_id: UUID,
        limit: int = 20,
        offset: int = 0,
    ) -> LessonAttemptsResultDTO:
        return await self._list_lesson_attempts.execute(
            user_id=user_id,
            lesson_id=lesson_id,
            limit=limit,
            offset=offset,
        )

    async def skip(
        self,
        user_id: UUID,
        session_id: UUID,
        sentence_index: int,
    ) -> SkipSentenceResultDTO:
        return await self._skip.execute(
            user_id=user_id,
            session_id=session_id,
            sentence_index=sentence_index,
        )

    async def hint(
        self,
        user_id: UUID,
        session_id: UUID,
        sentence_index: int,
        level: int,
    ) -> HintResultDTO:
        return await self._hint.execute(
            user_id=user_id,
            session_id=session_id,
            sentence_index=sentence_index,
            level=level,
        )

    async def finish(
        self,
        user_id: UUID,
        session_id: UUID,
    ) -> SessionResultDTO:
        return await self._finish.execute(user_id=user_id, session_id=session_id)
