"""Shared input-length guard across all scoring strategies."""

from app.domain.exceptions.practice_errors import InputTooLongError
from app.domain.services.word_aligner import MAX_ALIGN_TOKENS

MAX_SCORING_CHARS = 2000
MAX_SCORING_TOKENS = MAX_ALIGN_TOKENS


def validate_scoring_bounds(reference: str, hypothesis: str) -> tuple[list[str], list[str]]:
    """Enforce a single character and token budget across every scoring strategy."""
    max_chars = max(len(reference), len(hypothesis))
    if max_chars > MAX_SCORING_CHARS:
        raise InputTooLongError(
            f"Input exceeds maximum of {MAX_SCORING_CHARS} characters (got {max_chars})."
        )

    ref_tokens = reference.split()
    hyp_tokens = hypothesis.split()
    max_tokens = max(len(ref_tokens), len(hyp_tokens))
    if max_tokens > MAX_SCORING_TOKENS:
        raise InputTooLongError(
            f"Input exceeds maximum of {MAX_SCORING_TOKENS} tokens (got {max_tokens})."
        )

    return ref_tokens, hyp_tokens
