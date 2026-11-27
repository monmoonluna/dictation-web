"""SubmitAttempt use case."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from app.application.dto.practice_dto import SubmitAttemptResultDTO
from app.domain.entities.attempt import Attempt, AttemptStatus
from app.domain.exceptions.practice_errors import (
    SentenceNotFoundError,
    SessionAlreadyFinishedError,
    SessionNotFoundError,
)
from app.domain.ports.attempt_repository import AttemptRepository
from app.domain.ports.practice_session_repository import PracticeSessionRepository
from app.domain.ports.sentence_reader import SentenceReader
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
        session_id: UUID,
        sentence_id: UUID,
        typed_text: str,
    ) -> SubmitAttemptResultDTO:
        session = await self._session_repo.find_by_id(session_id)
        if session is None or session.user_id != user_id:
            raise SessionNotFoundError(f"Session {session_id} not found.")
        if session.finished_at is not None:
            raise SessionAlreadyFinishedError("Cannot submit attempt to a finished session.")

        sentence = await self._sentence_reader.get_sentence(sentence_id)
        if sentence is None or sentence.lesson_id != session.lesson_id:
            raise SentenceNotFoundError(f"Sentence {sentence_id} not found in session lesson.")

        ref_tokens = self._normalizer.tokenize(sentence.text)
        hyp_tokens = self._normalizer.tokenize(typed_text)
        clean_ref = " ".join(ref_tokens)
        clean_hyp = " ".join(hyp_tokens)

        strategy = ScoringStrategyRegistry.create(session.strategy_name)
        scoring_result = await strategy.calculate(clean_ref, clean_hyp)
        diff = self._aligner.align(ref_tokens, hyp_tokens)
        report = (
            FeedbackReportBuilder().with_word_diff(diff).with_score(scoring_result.score).build()
        )

        hints_used = session.hint_counts.get(sentence_id, 0)
        attempt = Attempt(
            id=uuid4(),
            session_id=session.id,
            user_id=user_id,
            sentence_id=sentence.id,
            reference_text=sentence.text,
            typed_text=typed_text,
            score=report.score,
            strategy_name=session.strategy_name,
            status=AttemptStatus.SUBMITTED,
            hints_used=hints_used,
            word_diff=list(report.word_diff),
            created_at=datetime.now(UTC),
        )
        saved = await self._attempt_repo.save(attempt)

        return SubmitAttemptResultDTO(
            attempt_id=saved.id,
            sentence_id=saved.sentence_id,
            score=saved.score,
            score_percent=report.score_percent,
            strategy=saved.strategy_name,
            status=saved.status,
            word_diff=saved.word_diff,
            error_summary=report.error_summary,
            details=scoring_result.details,
            hints_used=saved.hints_used,
        )
