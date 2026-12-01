"""Exact match scoring strategy."""

from app.domain.ports.scoring_strategy import ScoringResult, ScoringStrategy
from app.domain.services.scoring._bounds import validate_scoring_bounds
from app.domain.services.scoring.registry import scoring_strategy


@scoring_strategy("exact_match")
class ExactMatchScoring(ScoringStrategy):
    """Assigns 1.0 if normalized reference and hypothesis are identical, else 0.0."""

    async def calculate(self, reference: str, hypothesis: str) -> ScoringResult:
        validate_scoring_bounds(reference, hypothesis)
        is_exact = reference == hypothesis
        score = 1.0 if is_exact else 0.0
        return ScoringResult(score=score, details={"exact": score})
