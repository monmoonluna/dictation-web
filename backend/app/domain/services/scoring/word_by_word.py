"""Word-by-word accuracy scoring strategy."""

import asyncio

from app.domain.ports.scoring_strategy import ScoringResult, ScoringStrategy
from app.domain.services.scoring._bounds import validate_scoring_bounds
from app.domain.services.scoring.registry import scoring_strategy
from app.domain.services.word_aligner import WordAligner, count_ops


@scoring_strategy("word_by_word")
class WordByWordScoring(ScoringStrategy):
    """Scores accuracy as correct / max(len(reference_words), len(hypothesis_words))."""

    def __init__(self) -> None:
        self._aligner = WordAligner()

    async def calculate(self, reference: str, hypothesis: str) -> ScoringResult:
        ref_tokens, hyp_tokens = validate_scoring_bounds(reference, hypothesis)

        max_words = max(len(ref_tokens), len(hyp_tokens))
        if max_words == 0:
            return ScoringResult(
                score=1.0,
                details={"correct": 0.0, "wrong": 0.0, "missing": 0.0, "extra": 0.0},
            )

        diff = await asyncio.to_thread(self._aligner.align, ref_tokens, hyp_tokens)
        counts = count_ops(diff)
        score = counts["correct"] / max_words
        return ScoringResult(
            score=score,
            details={k: float(v) for k, v in counts.items()},
        )
