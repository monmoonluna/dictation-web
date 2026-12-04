"""Unit tests for WerScoring."""

import pytest

from app.domain.services.scoring.wer import WerScoring


async def test_wer_substitution_deletion_insertion() -> None:
    strategy = WerScoring()

    sub = await strategy.calculate("a b c d", "a x c d")
    assert sub.score == pytest.approx(0.75)
    assert sub.details == {
        "wer": 0.25,
        "substitutions": 1.0,
        "deletions": 0.0,
        "insertions": 0.0,
        "reference_words": 4.0,
    }

    dele = await strategy.calculate("a b c d", "a c d")
    assert dele.score == pytest.approx(0.75)
    assert dele.details["deletions"] == 1.0

    ins = await strategy.calculate("a b", "a x b")
    assert ins.score == pytest.approx(0.5)
    assert ins.details["insertions"] == 1.0


async def test_wer_greater_than_one_clamps_score_to_zero() -> None:
    strategy = WerScoring()
    result = await strategy.calculate("hello", "one two three four")

    assert result.details["wer"] > 1.0
    assert result.score == 0.0


async def test_wer_empty_reference() -> None:
    strategy = WerScoring()

    both_empty = await strategy.calculate("", "")
    assert both_empty.score == 1.0
    assert both_empty.details["wer"] == 0.0

    only_hyp = await strategy.calculate("", "extra words")
    assert only_hyp.score == 0.0
    assert only_hyp.details["insertions"] == 2.0
