"""CLI tool to manually test text normalization, scoring strategies, and word diff."""

import argparse
import asyncio
import sys

from app.domain.exceptions.practice_errors import UnknownScoringStrategyError
from app.domain.services.scoring import ScoringStrategyRegistry
from app.domain.services.text_normalizer import TextNormalizer
from app.domain.services.word_aligner import WordAligner


async def _run(reference: str, hypothesis: str, strategy_name: str | None) -> int:
    normalizer = TextNormalizer()
    norm_ref = normalizer.normalize(reference)
    norm_hyp = normalizer.normalize(hypothesis)

    print(f"Normalized reference : {norm_ref!r}")
    print(f"Normalized hypothesis: {norm_hyp!r}")
    print()

    names = [strategy_name] if strategy_name else ScoringStrategyRegistry.available()
    print("Scores:")
    for name in names:
        try:
            strategy = ScoringStrategyRegistry.create(name)
        except UnknownScoringStrategyError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        result = await strategy.calculate(norm_ref, norm_hyp)
        print(f"  {name:<14}: {result.score:.4f}  details={result.details}")

    print("\nWord diff:")
    diff = WordAligner().align(norm_ref.split(), norm_hyp.split())
    for item in diff:
        exp = item.expected if item.expected is not None else "-"
        act = item.actual if item.actual is not None else "-"
        print(f"  [{item.position:>2}] {item.op.value:<8} expected={exp:<12} actual={act}")

    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Test dictation scoring strategies.")
    parser.add_argument("reference", help="Reference sentence")
    parser.add_argument("hypothesis", help="Learner typed sentence")
    parser.add_argument("--strategy", help="Run a single strategy by name", default=None)
    args = parser.parse_args()

    raise SystemExit(asyncio.run(_run(args.reference, args.hypothesis, args.strategy)))


if __name__ == "__main__":
    main()
