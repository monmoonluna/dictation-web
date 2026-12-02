"""SplitSentences: regroup timed words into sentences.

A sentence ends at . ? ! or at a pause. It may run over two segments. A segment without
words is kept whole: there is no honest way to time a cut inside it.
"""

import math
from dataclasses import replace

from app.application.pipeline.context import Piece, PipelineContext, Word, piece_from_words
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

        def close() -> None:
            if current:
                result.append(piece_from_words(tuple(current), start, end))
                current.clear()

        for piece in context.pieces:
            if piece.words and not _times_make_sense(piece.words):
                context.warnings.append("word times make no sense; using segment timing")
                piece = replace(piece, words=())
            if not piece.words:
                close()
                result.append(piece)
                continue
            for word in piece.words:
                if current and self._must_separate(current[-1], word):
                    close()
                if not current:
                    start = piece.start_seconds
                current.append(word)
                end = piece.end_seconds
                if _ends_sentence(word):
                    close()
        close()
        context.pieces = result

    @staticmethod
    def _must_separate(before: Word, after: Word) -> bool:
        if after.start_seconds < before.start_seconds:
            return True  # overlapping segments: never glue words that go back in time
        # Rounded: 1.7 - 1.0 is 0.69999... in floating point.
        return round(after.start_seconds - before.end_seconds, 3) >= PAUSE_SECONDS
