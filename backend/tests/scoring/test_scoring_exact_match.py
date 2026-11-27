"""Unit tests for ExactMatchScoring."""

from app.domain.services.scoring.exact_match import ExactMatchScoring


async def test_exact_match_identical_strings() -> None:
    strategy = ExactMatchScoring()
    result = await strategy.calculate("hello world", "hello world")

    assert result.score == 1.0
    assert result.details == {"exact": 1.0}


async def test_exact_match_different_strings() -> None:
    strategy = ExactMatchScoring()
    result = await strategy.calculate("hello world", "hello word")

    assert result.score == 0.0
    assert result.details == {"exact": 0.0}


async def test_exact_match_both_empty() -> None:
    strategy = ExactMatchScoring()
    result = await strategy.calculate("", "")

    assert result.score == 1.0
    assert result.details == {"exact": 1.0}
