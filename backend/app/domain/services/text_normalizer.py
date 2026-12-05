"""Text normalization service for dictation scoring."""

import re
import unicodedata
from dataclasses import dataclass

CONTRACTIONS: dict[str, str] = {
    "ain't": "is not",
    "aren't": "are not",
    "can't": "cannot",
    "could've": "could have",
    "couldn't": "could not",
    "didn't": "did not",
    "doesn't": "does not",
    "don't": "do not",
    "gonna": "going to",
    "hadn't": "had not",
    "hasn't": "has not",
    "haven't": "have not",
    "he'd": "he would",
    "he'll": "he will",
    "he's": "he is",
    "how's": "how is",
    "i'd": "i would",
    "i'll": "i will",
    "i'm": "i am",
    "i've": "i have",
    "isn't": "is not",
    "it'd": "it would",
    "it'll": "it will",
    "it's": "it is",
    "let's": "let us",
    "might've": "might have",
    "must've": "must have",
    "mustn't": "must not",
    "needn't": "need not",
    "oughtn't": "ought not",
    "shan't": "shall not",
    "she'd": "she would",
    "she'll": "she will",
    "she's": "she is",
    "should've": "should have",
    "shouldn't": "should not",
    "that'd": "that would",
    "that'll": "that will",
    "that's": "that is",
    "there'd": "there would",
    "there'll": "there will",
    "there's": "there is",
    "they'd": "they would",
    "they'll": "they will",
    "they're": "they are",
    "they've": "they have",
    "this'll": "this will",
    "wanna": "want to",
    "wasn't": "was not",
    "we'd": "we would",
    "we'll": "we will",
    "we're": "we are",
    "we've": "we have",
    "weren't": "were not",
    "what'd": "what did",
    "what'll": "what will",
    "what's": "what is",
    "when's": "when is",
    "where'd": "where did",
    "where's": "where is",
    "who'll": "who will",
    "who's": "who is",
    "who've": "who have",
    "why's": "why is",
    "won't": "will not",
    "would've": "would have",
    "wouldn't": "would not",
    "y'all": "you all",
    "you'd": "you would",
    "you'll": "you will",
    "you're": "you are",
    "you've": "you have",
}

_WORD_CHAR_RE = re.compile(r"\w")


def _is_word_or_mark(ch: str) -> bool:
    return bool(_WORD_CHAR_RE.match(ch)) or unicodedata.category(ch).startswith("M")


def _strip_punctuation_preserving_marks(text: str) -> str:
    """Replace punctuation with spaces while keeping digits, apostrophes, and attached M* marks."""
    chars = list(text)
    length = len(chars)
    prev_kept_word = False

    for idx, ch in enumerate(chars):
        if ch == "'":
            prev_kept_word = False
            continue
        if (
            ch in {".", ","}
            and 0 < idx < length - 1
            and text[idx - 1].isdigit()
            and text[idx + 1].isdigit()
        ):
            prev_kept_word = False
            continue
        if ch.isspace():
            prev_kept_word = False
            continue
        if ch != "_" and _WORD_CHAR_RE.match(ch):
            prev_kept_word = True
            continue
        if prev_kept_word and unicodedata.category(ch).startswith("M"):
            continue
        chars[idx] = " "
        prev_kept_word = False

    return "".join(chars)


def _strip_edge_apostrophes(text: str) -> str:
    if "'" not in text:
        return text
    chars = list(text)
    length = len(chars)
    for idx, ch in enumerate(chars):
        if ch != "'":
            continue
        has_left = idx > 0 and _is_word_or_mark(text[idx - 1])
        has_right = idx + 1 < length and _is_word_or_mark(text[idx + 1])
        if not (has_left and has_right):
            chars[idx] = " "
    return "".join(chars)


_CONTRACTION_RE = re.compile(
    r"\b(" + "|".join(re.escape(k) for k in sorted(CONTRACTIONS, key=len, reverse=True)) + r")\b",
    flags=re.IGNORECASE,
)


@dataclass(frozen=True)
class NormalizationOptions:
    """Configuration flags for text normalization."""

    lowercase: bool = True
    strip_punctuation: bool = True
    expand_contractions: bool = True
    collapse_whitespace: bool = True


class TextNormalizer:
    """Normalize reference and learner texts before scoring.

    Contraction expansion applies deterministically to the entries in `CONTRACTIONS`;
    unlisted forms keep their intra-word apostrophe intact.
    """

    def __init__(self, options: NormalizationOptions | None = None) -> None:
        self._options = options or NormalizationOptions()

    def normalize(self, text: str) -> str:
        """Apply configured normalization steps and return the cleaned string."""
        result = unicodedata.normalize("NFC", text).replace("\u2019", "'").replace("\u2018", "'")

        if self._options.expand_contractions:
            result = _CONTRACTION_RE.sub(self._replace_contraction, result)

        if self._options.lowercase:
            result = result.lower()

        if self._options.strip_punctuation:
            # Preserve intra-word apostrophes (e.g. possessives, unexpanded contractions),
            # digit separators (e.g. 3.5, 1,000), and M* marks attached to a word char.
            result = _strip_punctuation_preserving_marks(result)
            result = _strip_edge_apostrophes(result)

        if self._options.collapse_whitespace:
            result = " ".join(result.split())

        return result

    def tokenize(self, text: str) -> list[str]:
        """Normalize text and split into word tokens."""
        cleaned = self.normalize(text)
        return cleaned.split() if cleaned else []

    def _replace_contraction(self, match: re.Match[str]) -> str:
        raw = match.group(0)
        expanded = CONTRACTIONS[raw.lower()]
        if not self._options.lowercase and raw[0].isupper():
            return expanded[0].upper() + expanded[1:]
        return expanded
