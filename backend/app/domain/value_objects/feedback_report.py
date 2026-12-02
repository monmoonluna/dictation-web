"""Immutable FeedbackReport value object."""

from dataclasses import dataclass

from app.domain.value_objects.hint import Hint
from app.domain.value_objects.word_diff import WordDiffItem


@dataclass(frozen=True)
class FeedbackReport:
    """Structured feedback produced for a learner's dictation attempt."""

    word_diff: tuple[WordDiffItem, ...]
    score: float
    score_percent: int
    error_summary: dict[str, int]
    hints: tuple[Hint, ...] = ()
