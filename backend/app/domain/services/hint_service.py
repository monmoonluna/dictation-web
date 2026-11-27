"""Hint generation service for dictation practice."""

from app.domain.exceptions.practice_errors import PracticeError
from app.domain.services.text_normalizer import TextNormalizer
from app.domain.services.word_aligner import WordAligner
from app.domain.value_objects.hint import Hint
from app.domain.value_objects.word_diff import WordOp


class HintService:
    """Generates 3-level progressive hints from normalized reference and typed text."""

    def __init__(
        self,
        normalizer: TextNormalizer | None = None,
        aligner: WordAligner | None = None,
    ) -> None:
        self._normalizer = normalizer or TextNormalizer()
        self._aligner = aligner or WordAligner()

    def build_hint(self, reference_text: str, typed_text: str, level: int) -> Hint:
        """Generate a hint at level 1 (word count), 2 (first letters), or 3 (next word)."""
        ref_tokens = self._normalizer.tokenize(reference_text)

        if level == 1:
            return Hint(level=1, text=f"{len(ref_tokens)} words")

        if level == 2:
            masked = [
                f"{token[0]}{'*' * (len(token) - 1)}" if len(token) > 1 else token
                for token in ref_tokens
            ]
            return Hint(level=2, text=" ".join(masked))

        if level == 3:
            hyp_tokens = self._normalizer.tokenize(typed_text)
            if not hyp_tokens:
                next_word = ref_tokens[0] if ref_tokens else ""
                return Hint(level=3, text=next_word)

            diff = self._aligner.align(ref_tokens, hyp_tokens)
            for item in diff:
                if item.op != WordOp.CORRECT and item.expected is not None:
                    return Hint(level=3, text=item.expected)
            return Hint(level=3, text=ref_tokens[0] if ref_tokens else "")

        raise PracticeError(f"Hint level must be 1, 2, or 3 (got {level}).")
