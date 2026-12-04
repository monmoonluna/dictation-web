"""Unit tests for FeedbackReportBuilder."""

import pytest

from app.domain.exceptions.practice_errors import IncompleteFeedbackError
from app.domain.services.feedback_report_builder import FeedbackReportBuilder
from app.domain.value_objects.hint import Hint
from app.domain.value_objects.word_diff import WordDiffItem, WordOp


def test_build_full_feedback_report() -> None:
    diff = [
        WordDiffItem(op=WordOp.CORRECT, expected="she", actual="she", position=0),
        WordDiffItem(op=WordOp.WRONG, expected="sells", actual="sell", position=1),
        WordDiffItem(op=WordOp.MISSING, expected="the", actual=None, position=2),
    ]
    report = (
        FeedbackReportBuilder()
        .with_word_diff(diff)
        .with_score(0.75)
        .with_hints([Hint(level=1, text="3 words")])
        .build()
    )

    assert report.score == 0.75
    assert report.score_percent == 75
    assert report.error_summary == {"correct": 1, "wrong": 1, "missing": 1, "extra": 0}
    assert len(report.hints) == 1


def test_build_without_required_fields_raises() -> None:
    builder = FeedbackReportBuilder()
    with pytest.raises(IncompleteFeedbackError) as exc_info:
        builder.build()
    assert exc_info.value.code == "INCOMPLETE_FEEDBACK"

    with pytest.raises(IncompleteFeedbackError):
        FeedbackReportBuilder().with_score(0.5).build()

    with pytest.raises(IncompleteFeedbackError):
        FeedbackReportBuilder().with_word_diff([]).build()


def test_builder_can_be_reused_after_reset() -> None:
    builder = FeedbackReportBuilder()
    first = builder.with_word_diff([]).with_score(1.0).build()
    second = builder.reset().with_word_diff([]).with_score(0.25).build()

    assert first.score_percent == 100
    assert second.score_percent == 25
