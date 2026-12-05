"""Hint generation service for dictation practice."""

import re
import unicodedata

from app.domain.exceptions.practice_errors import PracticeError
from app.domain.services.text_normalizer import TextNormalizer
from app.domain.services.word_aligner import WordAligner
from app.domain.value_objects.hint import Hint
from app.domain.value_objects.word_diff import WordOp

_WORD_CHAR_RE = re.compile(r"\w")


def _has_attached_word_base(text: str, start: int, idx: int) -> bool:
    """Return True if a mark at `idx` is preceded (through M* marks) by a word char >= `start`."""
    pos = idx
    while pos >= start and unicodedata.category(text[pos]).startswith("M"):
        pos -= 1
    return pos >= start and bool(_WORD_CHAR_RE.match(text[pos]))


def _clean_display_token(raw_token: str) -> str:
    normalized = (
        unicodedata.normalize("NFC", raw_token).replace("\u2019", "'").replace("\u2018", "'")
    )
    start = 0
    end = len(normalized)
    while start < end and not (_WORD_CHAR_RE.match(normalized[start]) or normalized[start] == "'"):
        start += 1
    while end > start:
        ch = normalized[end - 1]
        if _WORD_CHAR_RE.match(ch) or ch == "'":
            break
        if unicodedata.category(ch).startswith("M") and _has_attached_word_base(
            normalized, start, end - 1
        ):
            break
        end -= 1
    cleaned = normalized[start:end]
    return (cleaned or normalized).lower()


class HintService:
    """Generates 3-level progressive hints aligned with raw whitespace-delimited tokens."""

    def __init__(
        self,
        normalizer: TextNormalizer | None = None,
        aligner: WordAligner | None = None,
    ) -> None:
        self._normalizer = normalizer or TextNormalizer()
        self._aligner = aligner or WordAligner()

    def build_hint(self, reference_text: str, typed_text: str, level: int) -> Hint:
        """Generate a hint at level 1 (word count), 2 (first letters), or 3 (next word)."""
        raw_tokens = reference_text.split()

        if level == 1:
            return Hint(level=1, text=f"{len(raw_tokens)} words")

        if level == 2:
            masked = []
            for raw_tok in raw_tokens:
                display = _clean_display_token(raw_tok)
                masked.append(
                    f"{display[0]}{'*' * (len(display) - 1)}" if len(display) > 1 else display
                )
            return Hint(level=2, text=" ".join(masked))

        if level == 3:
            if not raw_tokens:
                return Hint(level=3, text="")

            hyp_tokens = self._normalizer.tokenize(typed_text)
            if not hyp_tokens:
                return Hint(level=3, text=_clean_display_token(raw_tokens[0]))

            norm_tokens: list[str] = []
            norm_to_raw: list[int] = []
            for raw_idx, raw_tok in enumerate(raw_tokens):
                for sub_tok in self._normalizer.tokenize(raw_tok):
                    norm_tokens.append(sub_tok)
                    norm_to_raw.append(raw_idx)

            if not norm_tokens:
                return Hint(level=3, text=_clean_display_token(raw_tokens[0]))

            diff = self._aligner.align(norm_tokens, hyp_tokens)
            ref_norm_idx = 0
            for item in diff:
                if item.op == WordOp.EXTRA:
                    continue
                if item.op != WordOp.CORRECT and ref_norm_idx < len(norm_to_raw):
                    raw_idx = norm_to_raw[ref_norm_idx]
                    return Hint(level=3, text=_clean_display_token(raw_tokens[raw_idx]))
                ref_norm_idx += 1

            return Hint(level=3, text=_clean_display_token(raw_tokens[0]))

        raise PracticeError(f"Hint level must be 1, 2, or 3 (got {level}).")
