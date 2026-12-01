"""Unit tests for edit_distance and LevenshteinScoring."""

import pytest

from app.domain.exceptions.practice_errors import InputTooLongError
from app.domain.services.edit_distance import levenshtein_distance
from app.domain.services.scoring._bounds import MAX_SCORING_CHARS
from app.domain.services.scoring.levenshtein import LevenshteinScoring


def test_levenshtein_distance_kitten_sitting() -> None:
    assert levenshtein_distance("kitten", "sitting") == 3
    assert levenshtein_distance("", "abc") == 3
    assert levenshtein_distance("abc", "abc") == 0


async def test_levenshtein_scoring_identical_and_empty() -> None:
    strategy = LevenshteinScoring()

    res_same = await strategy.calculate("hello", "hello")
    assert res_same.score == 1.0
    assert res_same.details == {"distance": 0.0, "max_length": 5.0}

    res_empty = await strategy.calculate("", "")
    assert res_empty.score == 1.0
    assert res_empty.details == {"distance": 0.0, "max_length": 0.0}

    res_ref_empty = await strategy.calculate("", "abc")
    assert res_ref_empty.score == 0.0
    assert res_ref_empty.details == {"distance": 3.0, "max_length": 3.0}


async def test_levenshtein_scoring_kitten_sitting_in_bounds() -> None:
    strategy = LevenshteinScoring()
    result = await strategy.calculate("kitten", "sitting")

    assert result.details == {"distance": 3.0, "max_length": 7.0}
    assert result.score == pytest.approx(1.0 - 3 / 7)
    assert 0.0 <= result.score <= 1.0


async def test_levenshtein_scoring_rejects_input_exceeding_max_chars() -> None:
    strategy = LevenshteinScoring()
    too_long = "a" * (MAX_SCORING_CHARS + 1)

    with pytest.raises(InputTooLongError) as exc_info:
        await strategy.calculate(too_long, "a")

    assert exc_info.value.code == "INPUT_TOO_LONG"
