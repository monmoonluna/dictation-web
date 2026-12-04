"""SplitSentences: regroup timed words into sentences.

A sentence ends at . ? ! or at a pause. It may run over two segments. A segment without
words is kept whole: there is no honest way to time a cut inside it.
"""

import math
import re
import unicodedata
from dataclasses import replace

from app.application.pipeline.context import (
    Piece,
    PipelineContext,
    Word,
    has_speech,
    last_end,
    piece_from_words,
)
from app.application.pipeline.handler import PipelineHandler

PAUSE_SECONDS = 0.7
_SENTENCE_END = (".", "?", "!", "…", "。", "？", "！")
_CLOSERS = "\"'”’»)]"
_OPENERS = "\"'“‘«(["
# A short list on purpose, of words usually followed by more of the sentence. "U.S." and
# "St." (after a street name) can end one: those two sentences then stay together, which
# does less harm than cutting "the U.S. embassy" in half.
_ABBREVIATIONS = frozenset(
    ["mr.", "mrs.", "ms.", "dr.", "prof.", "st.", "mt.", "vs.", "e.g.", "i.e.", "u.s."]
)


def _ends_sentence(word: Word) -> bool:
    text = word.text.strip().rstrip(_CLOSERS)
    return text.endswith(_SENTENCE_END) and text.lstrip(_OPENERS).lower() not in _ABBREVIATIONS


_NO_SPACE_SCRIPTS = (
    "CJK",
    "HIRAGANA",
    "KATAKANA",
    "IDEOGRAPHIC",
    "THAI",
    "LAO",
    "KHMER",
    "MYANMAR",
)
_NO_SPACE_BEFORE = ".,!?;:%…”)]}"
_NO_SPACE_AFTER = "-“([{"
_QUOTES = "'’\""  # each may open, close or (the first two) be an apostrophe
# 's 't 're 've 'll 'd 'm, and the end of "aujourd'hui"
_SUFFIX = re.compile(r"['’](?:s|t|re|ve|ll|d|m|hui)(?!\w)", re.IGNORECASE)
# l' d' j' qu' ... in French
_ELISION = re.compile(r"(?<!\w)(?:[cdjlmnst]|(?:jus|lors|puis|quoi)?qu)['’]$", re.IGNORECASE)


def _without_spaces(char: str) -> bool:
    """Chinese, Japanese, Thai... Full-width punctuation counts; Korean does use spaces."""
    name = unicodedata.name(char, "")
    if name.startswith("HANGUL"):
        return False
    return name.startswith(_NO_SPACE_SCRIPTS) or unicodedata.east_asian_width(char) in ("W", "F")


def _opens_or_elides(before: str) -> bool:
    """An opening quote stands after a space; l' and d' belong to the next word."""
    if before[-1:] not in _QUOTES:
        return False
    return before[-2:-1].isspace() or bool(_ELISION.search(before))


def _closes_or_is_suffix(after: str) -> bool:
    """A closing quote is followed by no letter; 's and 'll belong to the word before."""
    if after[:1] not in _QUOTES:
        return False
    return not after[1:2].isalnum() or bool(_SUFFIX.match(after))


def _needs_space(before: str, after: str) -> bool:
    """Whether two segments need a space between them that neither of them brings."""
    left, right = before[-1:], after[:1]
    if not left or not right or left.isspace() or right.isspace():
        return False
    if left in _NO_SPACE_AFTER or right in _NO_SPACE_BEFORE:
        return False
    if _opens_or_elides(before) or _closes_or_is_suffix(after):
        return False
    return not (_without_spaces(left) or _without_spaces(right))


def _times_make_sense(words: tuple[Word, ...]) -> bool:
    previous = -math.inf
    for word in words:
        if not (math.isfinite(word.start_seconds) and math.isfinite(word.end_seconds)):
            return False
        if word.end_seconds < word.start_seconds or word.start_seconds < previous:
            return False
        previous = word.start_seconds
    return True


class SplitSentences(PipelineHandler):
    def applies_to(self, context: PipelineContext) -> bool:
        return any(piece.words for piece in context.pieces)

    def process(self, context: PipelineContext) -> None:
        result: list[Piece] = []
        current: list[Word] = []
        start = end = 0.0
        spoken_until = -math.inf  # kept up to date, not searched again for every word

        def close() -> None:
            if not current:
                return
            words = tuple(current)
            current.clear()
            if any(has_speech(word.text) for word in words):
                result.append(piece_from_words(words, start, end))
                return
            # Punctuation alone is no sentence: it ends the one before, or is dropped.
            before = result[-1].words if result else ()
            if before and not self._must_separate(before[-1], last_end(before), words[0]):
                result[-1] = piece_from_words(before + words, result[-1].start_seconds, end)

        before = ""  # the last word of the piece before
        for piece in context.pieces:
            if piece.words and (
                _needs_space(before, piece.words[0].text)
                or self._opens_by_itself(piece.words[0], current, spoken_until, result)
            ):
                first = replace(piece.words[0], text=" " + piece.words[0].text)
                piece = replace(piece, words=(first, *piece.words[1:]))
            before = piece.words[-1].text if piece.words else ""
            if piece.words and not self._usable(piece.words, context.duration_seconds):
                context.warnings.append("word times make no sense; using segment timing")
                piece = replace(piece, words=())
            if not piece.words:
                close()
                if has_speech(piece.text):
                    result.append(piece)
                continue
            for word in piece.words:
                if current and self._must_separate(current[-1], spoken_until, word):
                    close()
                if not current:
                    start = piece.start_seconds
                    spoken_until = -math.inf
                current.append(word)
                spoken_until = max(spoken_until, word.end_seconds)
                end = piece.end_seconds
                if _ends_sentence(word):
                    close()
        close()
        context.pieces = result

    @classmethod
    def _opens_by_itself(
        cls, word: Word, current: list[Word], spoken_until: float, done: list[Piece]
    ) -> bool:
        """A lone quote with no speech right before it can only be an opening one."""
        if word.text not in tuple(_QUOTES):
            return False
        if current:
            return cls._must_separate(current[-1], spoken_until, word)
        before = done[-1].words if done else ()
        return not before or cls._must_separate(before[-1], last_end(before), word)

    @classmethod
    def _usable(cls, words: tuple[Word, ...], duration_seconds: float) -> bool:
        """Every sentence these words make must get a stretch of the audio. Otherwise the
        segment stays whole: two sentences must not share the same segment times."""
        if not _times_make_sense(words) or words[-1].start_seconds >= duration_seconds:
            return False
        sentence: list[Word] = []
        spoken_until = -math.inf
        for i, word in enumerate(words):
            sentence.append(word)
            spoken_until = max(spoken_until, word.end_seconds)
            last = i + 1 == len(words)
            if last or _ends_sentence(word) or cls._must_separate(word, spoken_until, words[i + 1]):
                # Punctuation may take no time: it never becomes a sentence alone.
                timeless = spoken_until <= max(0.0, sentence[0].start_seconds)
                if timeless and any(has_speech(w.text) for w in sentence):
                    return False
                sentence.clear()
                spoken_until = -math.inf
        return True

    @staticmethod
    def _must_separate(before: Word, spoken_until: float, after: Word) -> bool:
        if after.start_seconds < before.start_seconds:
            return True  # overlapping segments: never glue words that go back in time
        # From the end of all the words so far: one may still be spoken under the next.
        # Rounded: 1.7 - 1.0 is 0.69999... in floating point.
        return round(after.start_seconds - spoken_until, 3) >= PAUSE_SECONDS
