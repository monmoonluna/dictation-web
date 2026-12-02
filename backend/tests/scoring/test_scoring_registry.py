"""Unit tests for ScoringStrategyRegistry."""

from collections.abc import Iterator

import pytest

from app.domain.exceptions.practice_errors import UnknownScoringStrategyError
from app.domain.ports.scoring_strategy import ScoringResult, ScoringStrategy
from app.domain.services.scoring.exact_match import ExactMatchScoring
from app.domain.services.scoring.registry import ScoringStrategyRegistry, scoring_strategy


@pytest.fixture
def clean_registry() -> Iterator[None]:
    """Restore registry state after registering temporary test strategies."""
    ScoringStrategyRegistry._ensure_discovered()
    snapshot = dict(ScoringStrategyRegistry._strategies)
    try:
        yield
    finally:
        ScoringStrategyRegistry._strategies.clear()
        ScoringStrategyRegistry._strategies.update(snapshot)


def test_create_returns_exact_match_instance() -> None:
    strategy = ScoringStrategyRegistry.create("exact_match")
    assert isinstance(strategy, ExactMatchScoring)


def test_available_includes_exact_match() -> None:
    assert "exact_match" in ScoringStrategyRegistry.available()


def test_create_unknown_strategy_raises() -> None:
    with pytest.raises(UnknownScoringStrategyError) as exc_info:
        ScoringStrategyRegistry.create("non_existent_strategy")

    assert exc_info.value.code == "UNKNOWN_STRATEGY"


async def test_custom_strategy_registers_via_decorator(clean_registry: None) -> None:
    @scoring_strategy("dummy_test_strategy")
    class DummyStrategy(ScoringStrategy):
        async def calculate(self, reference: str, hypothesis: str) -> ScoringResult:
            return ScoringResult(score=0.5, details={"dummy": 1.0})

    created = ScoringStrategyRegistry.create("dummy_test_strategy")
    assert isinstance(created, DummyStrategy)
    assert "dummy_test_strategy" in ScoringStrategyRegistry.available()
    result = await created.calculate("a", "b")
    assert result.score == 0.5
