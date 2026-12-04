"""Builder pattern for constructing immutable FeedbackReport objects."""

from collections.abc import Sequence
from typing import Self

from app.domain.exceptions.practice_errors import IncompleteFeedbackError
from app.domain.services.word_aligner import count_ops
from app.domain.value_objects.feedback_report import FeedbackReport
from app.domain.value_objects.hint import Hint
from app.domain.value_objects.word_diff import WordDiffItem


class FeedbackReportBuilder:
    """Step-by-step builder for FeedbackReport."""

    def __init__(self) -> None:
        self._word_diff: tuple[WordDiffItem, ...] | None = None
        self._score: float | None = None
        self._hints: tuple[Hint, ...] = ()

    def with_word_diff(self, diff: Sequence[WordDiffItem]) -> Self:
        """Set word-level diff items."""
        self._word_diff = tuple(diff)
        return self

    def with_score(self, score: float) -> Self:
        """Set normalized score in [0.0, 1.0]."""
        self._score = score
        return self

    def with_hints(self, hints: Sequence[Hint]) -> Self:
        """Attach optional hints to the report."""
        self._hints = tuple(hints)
        return self

    def reset(self) -> Self:
        """Clear builder state for reuse."""
        self._word_diff = None
        self._score = None
        self._hints = ()
        return self

    def build(self) -> FeedbackReport:
        """Validate required parts and return an immutable FeedbackReport."""
        if self._word_diff is None or self._score is None:
            raise IncompleteFeedbackError(
                "FeedbackReport requires both word_diff and score before building."
            )

        summary = count_ops(self._word_diff)
        return FeedbackReport(
            word_diff=self._word_diff,
            score=self._score,
            score_percent=round(self._score * 100),
            error_summary=summary,
            hints=self._hints,
        )
