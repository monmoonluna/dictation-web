"""Unit tests for WordByWordScoring."""

import pytest

from app.domain.services.scoring.word_by_word import WordByWordScoring


async def test_word_by_word_all_operations() -> None:
    strategy = WordByWordScoring()

    res = await strategy.calculate("a b c d e f", "a x d e f g")
    # ref=6, hyp=6, correct=4 ("a", "d", "e", "f") -> 4/6
    assert res.score == pytest.approx(4 / 6)
    assert res.details == {"correct": 4.0, "wrong": 1.0, "missing": 1.0, "extra": 1.0}


async def test_word_by_word_empty_cases() -> None:
    strategy = WordByWordScoring()

    both_empty = await strategy.calculate("", "")
    assert both_empty.score == 1.0

    only_hyp = await strategy.calculate("", "hello")
    assert only_hyp.score == 0.0
    assert only_hyp.details["extra"] == 1.0
