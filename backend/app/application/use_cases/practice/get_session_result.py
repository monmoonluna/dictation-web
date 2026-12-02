"""GetSessionResult and FinishSession use cases."""

from datetime import UTC, datetime
from uuid import UUID

from app.application.dto.practice_dto import SentenceResultDTO, SessionResultDTO
from app.domain.entities.attempt import Attempt
from app.domain.entities.practice_session import PracticeSession
from app.domain.exceptions.errors import LessonNotFoundError
from app.domain.exceptions.practice_errors import (
    SessionAlreadyFinishedError,
    SessionNotFoundError,
)
from app.domain.ports.attempt_repository import AttemptRepository
from app.domain.ports.practice_session_repository import PracticeSessionRepository
from app.domain.ports.sentence_reader import SentenceReader
from app.domain.value_objects.reference_sentence import ReferenceSentence


def build_session_result(
    session: PracticeSession,
    lesson_sentences: list[ReferenceSentence],
    attempts: list[Attempt],
    total_score_override: float | None = None,
) -> SessionResultDTO:
    """Compute per-sentence and overall lesson results from latest attempts."""
    attempts_by_sentence: dict[int, list[Attempt]] = {}
    for attempt in attempts:
        attempts_by_sentence.setdefault(attempt.sentence_index, []).append(attempt)

    sentence_results: list[SentenceResultDTO] = []
    score_sum = 0.0
    weakest_index: int | None = None
    weakest_score = 1.0

    target_indexes = (
        [s.index for s in lesson_sentences]
        if lesson_sentences
        else sorted(attempts_by_sentence.keys())
    )

    for sentence_index in target_indexes:
        sent_attempts = attempts_by_sentence.get(sentence_index, [])
        if sent_attempts:
            latest = max(
                enumerate(sent_attempts),
                key=lambda pair: (pair[1].created_at, pair[0]),
            )[1]
            score = latest.score
            status = latest.status
            word_diff = latest.word_diff
        else:
            score = 0.0
            status = None
            word_diff = []

        score_sum += score
        if score < weakest_score:
            weakest_score = score
            weakest_index = sentence_index

        sentence_results.append(
            SentenceResultDTO(
                sentence_index=sentence_index,
                score=score,
                status=status,
                attempts=len(sent_attempts),
                word_diff=word_diff,
            )
        )

    total_score = (
        total_score_override
        if total_score_override is not None
        else (score_sum / len(target_indexes) if target_indexes else 0.0)
    )
    return SessionResultDTO(
        session_id=session.id,
        lesson_id=session.lesson_id,
        strategy=session.strategy_name,
        total_score=total_score,
        total_score_percent=round(total_score * 100),
        finished_at=session.finished_at,
        sentences=sentence_results,
        weakest_sentence_index=weakest_index,
    )


class GetSessionResult:
    """Retrieve current or final results for a practice session."""

    def __init__(
        self,
        session_repo: PracticeSessionRepository,
        attempt_repo: AttemptRepository,
        sentence_reader: SentenceReader,
    ) -> None:
        self._session_repo = session_repo
        self._attempt_repo = attempt_repo
        self._sentence_reader = sentence_reader

    async def execute(self, user_id: UUID, session_id: UUID) -> SessionResultDTO:
        session = await self._session_repo.find_by_id(session_id)
        if session is None or session.user_id != user_id:
            raise SessionNotFoundError(f"Session {session_id} not found.")

        lesson_sentences = (
            await self._sentence_reader.list_by_lesson(session.lesson_id)
            if session.lesson_id is not None
            else []
        )
        attempts = await self._attempt_repo.list_by_session(session.id)
        return build_session_result(
            session,
            lesson_sentences,
            attempts,
            total_score_override=session.total_score,
        )


class FinishSession:
    """Finalize a practice session and persist its total lesson score."""

    def __init__(
        self,
        session_repo: PracticeSessionRepository,
        attempt_repo: AttemptRepository,
        sentence_reader: SentenceReader,
    ) -> None:
        self._session_repo = session_repo
        self._attempt_repo = attempt_repo
        self._sentence_reader = sentence_reader

    async def execute(self, user_id: UUID, session_id: UUID) -> SessionResultDTO:
        session = await self._session_repo.find_by_id(session_id)
        if session is None or session.user_id != user_id:
            raise SessionNotFoundError(f"Session {session_id} not found.")
        if session.finished_at is not None:
            raise SessionAlreadyFinishedError("Session is already finished.")
        if session.lesson_id is None:
            raise LessonNotFoundError("Lesson no longer exists.")

        lesson_sentences = await self._sentence_reader.list_by_lesson(session.lesson_id)
        attempts = await self._attempt_repo.list_by_session(session.id)
        result = build_session_result(session, lesson_sentences, attempts)

        finished_at = datetime.now(UTC)
        updated = await self._session_repo.finish_if_active(
            session.id,
            finished_at=finished_at,
            total_score=result.total_score,
        )
        if updated is None:
            raise SessionAlreadyFinishedError("Session is already finished.")
        return build_session_result(
            updated,
            lesson_sentences,
            attempts,
            total_score_override=updated.total_score,
        )
