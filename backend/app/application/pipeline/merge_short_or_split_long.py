"""MergeShortOrSplitLong: keep sentences comfortable to listen to.

Skips by itself when no piece has words: cutting without word times would be guessing.
"""

from itertools import accumulate

from app.application.pipeline.context import (
    Piece,
    PipelineContext,
    Word,
    has_speech,
    last_end,
    piece_from_words,
)
from app.application.pipeline.handler import PipelineHandler
from app.application.pipeline.split_sentences import PAUSE_SECONDS

MIN_SECONDS = 1.5
MAX_SECONDS = 15.0
MAX_WORDS = 25
_COMMAS = (",", ";", ":", "，", "、", "；", "：")


def _length(words: tuple[Word, ...]) -> float:
    # Rounded only to hide floating-point noise, far below any real time step.
    return round(last_end(words) - words[0].start_seconds, 6)


def _too_long(words: tuple[Word, ...]) -> bool:
    return _length(words) > MAX_SECONDS or len(words) > MAX_WORDS


def _short(piece: Piece) -> bool:
    return _length(piece.words) < MIN_SECONDS


class MergeShortOrSplitLong(PipelineHandler):
    def applies_to(self, context: PipelineContext) -> bool:
        return any(piece.words for piece in context.pieces)

    def process(self, context: PipelineContext) -> None:
        # Split first: a short piece can then join the first part of a long sentence.
        # Merging never makes a piece too long, so nothing needs splitting again.
        parts = [part for piece in context.pieces for part in self._split(piece, context)]
        context.pieces = self._merged(parts)

    @classmethod
    def _merged(cls, pieces: list[Piece]) -> list[Piece]:
        """Join a short piece to the next one; one still short then joins the one before."""
        forward: list[Piece] = []
        for piece in pieces:
            previous = forward[-1] if forward else None
            if (
                previous
                and previous.words
                and _short(previous)
                and (joined := cls._joined(previous, piece))
            ):
                forward[-1] = joined
                continue
            forward.append(piece)
        result: list[Piece] = []
        for piece in forward:
            if (
                result
                and piece.words
                and _short(piece)
                and (joined := cls._joined(result[-1], piece))
            ):
                result[-1] = joined
                continue
            result.append(piece)
        return result

    @staticmethod
    def _joined(first: Piece, second: Piece) -> Piece | None:
        """The two as one, or None: no word times, out of order, too long, or a pause
        between them (a clip that is mostly silence is no help to dictation)."""
        if not (first.words and second.words):
            return None
        words = first.words + second.words
        in_order = first.words[-1].start_seconds <= second.words[0].start_seconds
        gap = round(second.words[0].start_seconds - last_end(first.words), 3)
        if not in_order or gap >= PAUSE_SECONDS or _too_long(words):
            return None
        return piece_from_words(words, first.start_seconds, second.end_seconds)

    def _split(self, piece: Piece, context: PipelineContext) -> list[Piece]:
        if not piece.words or not _too_long(piece.words):
            return [piece]
        result: list[Piece] = []
        waiting = [piece]  # a stack, so the number of cuts is not limited by recursion
        while waiting:
            part = waiting.pop()
            cut = self._cut_point(part.words) if _too_long(part.words) else None
            if cut is None:
                if _too_long(part.words):
                    context.warnings.append("a long sentence has no safe place to cut; kept whole")
                result.append(part)
                continue
            for words in (part.words[cut:], part.words[:cut]):  # the first part on top
                waiting.append(piece_from_words(words, piece.start_seconds, piece.end_seconds))
        return result

    @staticmethod
    def _cut_point(words: tuple[Word, ...]) -> int | None:
        """Index of the first word of the second part: the comma nearest the middle,
        otherwise the longest pause (nearest the middle, if several are as long, as in
        unbroken speech where there is none). Neither part may become too short, or be
        punctuation alone."""
        ends = [word.end_seconds for word in words]
        before = list(accumulate(ends, max))  # when words[: i + 1] have all ended
        after = list(accumulate(reversed(ends), max))[::-1]  # when words[i:] have
        spoken = [i for i, word in enumerate(words) if has_speech(word.text)]
        if not spoken:
            return None
        candidates = [
            i
            for i in range(spoken[0] + 1, spoken[-1] + 1)
            if round(before[i - 1] - words[0].start_seconds, 6) >= MIN_SECONDS
            and round(after[i] - words[i].start_seconds, 6) >= MIN_SECONDS
        ]

        def from_middle(i: int) -> float:
            return abs(i - len(words) / 2)

        commas = [i for i in candidates if words[i - 1].text.rstrip().endswith(_COMMAS)]
        if commas:
            return min(commas, key=from_middle)

        def pause(i: int) -> float:
            return round(words[i].start_seconds - before[i - 1], 3)

        return max(candidates, key=lambda i: (pause(i), -from_middle(i)), default=None)
