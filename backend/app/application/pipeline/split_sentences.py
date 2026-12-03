"""SplitSentences: regroup timed words into sentences.

A sentence ends at . ? ! or at a pause. It may run over two segments. A segment without
words is kept whole: there is no honest way to time a cut inside it.
"""

import math
from dataclasses import replace

from app.application.pipeline.context import (
    Piece,
    PipelineContext,
    Word,
    piece_from_words,
)
from app.application.pipeline.handler import PipelineHandler

PAUSE_SECONDS = 0.7
_SENTENCE_END = (".", "?", "!", "…", "。", "？", "！")
_CLOSERS = "\"'”’»)]"


def _ends_sentence(word: Word) -> bool:
    return word.text.rstrip().rstrip(_CLOSERS).endswith(_SENTENCE_END)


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
            if current:
                result.append(piece_from_words(tuple(current), start, end))
                current.clear()

        for piece in context.pieces:
            if piece.words and not self._usable(piece.words, context.duration_seconds):
                context.warnings.append("word times make no sense; using segment timing")
                piece = replace(piece, words=())
            if not piece.words:
                close()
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
                if spoken_until <= max(0.0, sentence[0].start_seconds):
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
