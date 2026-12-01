"""Word Error Rate (WER) scoring strategy."""

import asyncio

from app.domain.ports.scoring_strategy import ScoringResult, ScoringStrategy
from app.domain.services.scoring._bounds import validate_scoring_bounds
from app.domain.services.scoring.registry import scoring_strategy
from app.domain.services.word_aligner import WordAligner, count_ops


@scoring_strategy("wer")
class WerScoring(ScoringStrategy):
    """Scores word accuracy as max(0.0, 1.0 - (S + D + I) / N)."""

    def __init__(self) -> None:
        self._aligner = WordAligner()

    async def calculate(self, reference: str, hypothesis: str) -> ScoringResult:
        ref_tokens, hyp_tokens = validate_scoring_bounds(reference, hypothesis)

        if not ref_tokens:
            if not hyp_tokens:
                return ScoringResult(
                    score=1.0,
                    details={
                        "wer": 0.0,
                        "substitutions": 0.0,
                        "deletions": 0.0,
                        "insertions": 0.0,
                        "reference_words": 0.0,
                    },
                )
            insertions = float(len(hyp_tokens))
            return ScoringResult(
                score=0.0,
                details={
                    "wer": 1.0,
                    "substitutions": 0.0,
                    "deletions": 0.0,
                    "insertions": insertions,
                    "reference_words": 0.0,
                },
            )

        diff = await asyncio.to_thread(self._aligner.align, ref_tokens, hyp_tokens)
        counts = count_ops(diff)
        substitutions = float(counts["wrong"])
        deletions = float(counts["missing"])
        insertions = float(counts["extra"])
        ref_words = float(len(ref_tokens))

        wer = (substitutions + deletions + insertions) / ref_words
        score = max(0.0, 1.0 - wer)
        return ScoringResult(
            score=score,
            details={
                "wer": wer,
                "substitutions": substitutions,
                "deletions": deletions,
                "insertions": insertions,
                "reference_words": ref_words,
            },
        )
