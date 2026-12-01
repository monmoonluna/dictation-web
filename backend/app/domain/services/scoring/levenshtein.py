"""Character-level Levenshtein similarity scoring strategy."""

import asyncio

from app.domain.exceptions.practice_errors import InputTooLongError
from app.domain.ports.scoring_strategy import ScoringResult, ScoringStrategy
from app.domain.services.edit_distance import levenshtein_distance
from app.domain.services.scoring.registry import scoring_strategy

MAX_LEVENSHTEIN_CHARS = 2000


@scoring_strategy("levenshtein")
class LevenshteinScoring(ScoringStrategy):
    """Scores similarity as 1 - distance / max(len(reference), len(hypothesis))."""

    async def calculate(self, reference: str, hypothesis: str) -> ScoringResult:
        max_length = max(len(reference), len(hypothesis))
        if max_length == 0:
            return ScoringResult(score=1.0, details={"distance": 0.0, "max_length": 0.0})
        if max_length > MAX_LEVENSHTEIN_CHARS:
            raise InputTooLongError(
                f"Input exceeds maximum of {MAX_LEVENSHTEIN_CHARS} characters (got {max_length})."
            )

        dist = await asyncio.to_thread(levenshtein_distance, reference, hypothesis)
        score = max(0.0, 1.0 - dist / max_length)
        return ScoringResult(
            score=score,
            details={"distance": float(dist), "max_length": float(max_length)},
        )
