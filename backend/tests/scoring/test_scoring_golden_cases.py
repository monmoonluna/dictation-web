"""Golden test cases matching Section 3.4 of plan_phan_D.md."""

import pytest

from app.domain.exceptions.practice_errors import InputTooLongError
from app.domain.services.scoring import ScoringStrategyRegistry
from app.domain.services.scoring._bounds import MAX_SCORING_CHARS, MAX_SCORING_TOKENS
from app.domain.services.text_normalizer import TextNormalizer


async def test_golden_case_all_four_strategies() -> None:
    normalizer = TextNormalizer()
    ref = normalizer.normalize("She sells sea shells by the sea shore.")
    hyp = normalizer.normalize("she sell sea shells by sea shore")

    assert ref == "she sells sea shells by the sea shore"
    assert hyp == "she sell sea shells by sea shore"
    assert ScoringStrategyRegistry.available() == [
        "exact_match",
        "levenshtein",
        "wer",
        "word_by_word",
    ]

    exact = await ScoringStrategyRegistry.create("exact_match").calculate(ref, hyp)
    assert exact.score == 0.0
    assert exact.details == {"exact": 0.0}

    lev = await ScoringStrategyRegistry.create("levenshtein").calculate(ref, hyp)
    assert lev.details == {"distance": 5.0, "max_length": 37.0}
    assert lev.score == pytest.approx(1.0 - 5 / 37)

    wer = await ScoringStrategyRegistry.create("wer").calculate(ref, hyp)
    assert wer.score == pytest.approx(0.75)
    assert wer.details == {
        "wer": 0.25,
        "substitutions": 1.0,
        "deletions": 1.0,
        "insertions": 0.0,
        "reference_words": 8.0,
    }

    wbw = await ScoringStrategyRegistry.create("word_by_word").calculate(ref, hyp)
    assert wbw.score == pytest.approx(0.75)
    assert wbw.details == {"correct": 6.0, "wrong": 1.0, "missing": 1.0, "extra": 0.0}


async def test_all_strategies_enforce_identical_length_budget() -> None:
    over_chars = "a" * (MAX_SCORING_CHARS + 1)
    over_tokens = " ".join(["a"] * (MAX_SCORING_TOKENS + 1))

    for name in ScoringStrategyRegistry.available():
        strategy = ScoringStrategyRegistry.create(name)
        with pytest.raises(InputTooLongError):
            await strategy.calculate(over_chars, "a")
        with pytest.raises(InputTooLongError):
            await strategy.calculate(over_tokens, "a")
