"""SubmitAttempt use case."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from app.application.dto.practice_dto import SubmitAttemptResultDTO
from app.domain.entities.attempt import Attempt, AttemptStatus
from app.domain.entities.practice_session import PracticeMode
from app.domain.exceptions.errors import LessonNotFoundError
from app.domain.exceptions.practice_errors import (
    LessonSessionMismatchError,
    ModeNotSupportedError,
    SentenceNotFoundError,
    SessionAlreadyFinishedError,
    SessionNotFoundError,
)
from app.domain.ports.attempt_repository import AttemptRepository
from app.domain.ports.practice_session_repository import PracticeSessionRepository
from app.domain.ports.sentence_reader import SentenceReader
from app.domain.services.cloze import compute_cloze_indexes
from app.domain.services.feedback_report_builder import FeedbackReportBuilder
from app.domain.services.scoring import ScoringStrategyRegistry
from app.domain.services.text_normalizer import TextNormalizer
from app.domain.services.word_aligner import WordAligner


class SubmitAttempt:
    """Normalize, score, align, build feedback, and persist a learner attempt."""

    def __init__(
        self,
        session_repo: PracticeSessionRepository,
        attempt_repo: AttemptRepository,
        sentence_reader: SentenceReader,
        normalizer: TextNormalizer | None = None,
        aligner: WordAligner | None = None,
    ) -> None:
        self._session_repo = session_repo
        self._attempt_repo = attempt_repo
        self._sentence_reader = sentence_reader
        self._normalizer = normalizer or TextNormalizer()
        self._aligner = aligner or WordAligner()

    async def execute(
        self,
        user_id: UUID,
        sentence_index: int,
        typed_text: str,
        session_id: UUID | None = None,
        lesson_id: UUID | None = None,
        mode: str = PracticeMode.FULL.value,
        strategy_name: str = "word_by_word",
        difficulty: str | None = None,
    ) -> SubmitAttemptResultDTO:
        hints_used = 0
        resolved_lesson_id = lesson_id
        resolved_strategy = strategy_name
        resolved_mode_str = mode
        resolved_difficulty = difficulty

        if session_id is not None:
            session = await self._session_repo.find_by_id(session_id)
            if session is None or session.user_id != user_id:
                raise SessionNotFoundError(f"Session {session_id} not found.")
            if lesson_id is not None and session.lesson_id != lesson_id:
                raise LessonSessionMismatchError(
                    f"Session {session_id} does not belong to lesson {lesson_id}."
                )
            if session.finished_at is not None:
                raise SessionAlreadyFinishedError("Cannot submit attempt to a finished session.")
            if session.lesson_id is None:
                raise LessonNotFoundError("Lesson no longer exists.")
            resolved_lesson_id = session.lesson_id
            resolved_strategy = session.strategy_name
            resolved_mode_str = session.mode.value
            resolved_difficulty = session.difficulty
            hints_used = session.hint_counts.get(sentence_index, 0)

        if resolved_lesson_id is None:
            raise SentenceNotFoundError("Either session_id or lesson_id is required.")

        try:
            resolved_mode = PracticeMode(resolved_mode_str)
        except ValueError as exc:
            raise ModeNotSupportedError(
                f"Practice mode '{resolved_mode_str}' is not supported."
            ) from exc

        strategy = ScoringStrategyRegistry.create(resolved_strategy)

        await self._sentence_reader.ensure_lesson_readable(resolved_lesson_id, user_id)
        sentence = await self._sentence_reader.get_sentence(resolved_lesson_id, sentence_index)
        if sentence is None:
            raise SentenceNotFoundError(
                f"Sentence index {sentence_index} not found in lesson {resolved_lesson_id}."
            )

        ref_tokens = self._normalizer.tokenize(sentence.text)
        hyp_tokens = self._normalizer.tokenize(typed_text)
        clean_ref = " ".join(ref_tokens)
        clean_hyp = " ".join(hyp_tokens)

        scoring_result = await strategy.calculate(clean_ref, clean_hyp)
        diff = self._aligner.align(ref_tokens, hyp_tokens)
        report = (
            FeedbackReportBuilder().with_word_diff(diff).with_score(scoring_result.score).build()
        )
        cloze_indexes = compute_cloze_indexes(
            sentence.text.split(), resolved_mode, resolved_difficulty
        )

        attempt = Attempt(
            id=uuid4(),
            session_id=session_id,
            lesson_id=resolved_lesson_id,
            user_id=user_id,
            sentence_index=sentence.index,
            reference_text=sentence.text,
            typed_text=typed_text,
            score=report.score,
            strategy_name=resolved_strategy,
            status=AttemptStatus.SUBMITTED,
            hints_used=hints_used,
            word_diff=list(report.word_diff),
            cloze_indexes=cloze_indexes,
            created_at=datetime.now(UTC),
        )
        saved = await self._attempt_repo.save(attempt)

        return SubmitAttemptResultDTO(
            attempt_id=saved.id,
            lesson_id=saved.lesson_id,
            sentence_index=saved.sentence_index,
            score=saved.score,
            score_percent=report.score_percent,
            strategy=saved.strategy_name,
            mode=resolved_mode.value,
            status=saved.status,
            word_diff=saved.word_diff,
            error_summary=report.error_summary,
            details=scoring_result.details,
            cloze_indexes=saved.cloze_indexes,
            hints_used=saved.hints_used,
            created_at=saved.created_at,
        )
