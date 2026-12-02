"""MergeShortOrSplitLong: keep sentences comfortable to listen to.

Skips by itself when no piece has words: cutting without word times would be guessing.
"""

from app.application.pipeline.context import Piece, PipelineContext, Word, piece_from_words
from app.application.pipeline.handler import PipelineHandler

MIN_SECONDS = 1.5
MAX_SECONDS = 15.0
MAX_WORDS = 25
_COMMAS = (",", ";", ":", "，", "、", "；", "：")


def _length(words: tuple[Word, ...]) -> float:
    return round(words[-1].end_seconds - words[0].start_seconds, 3)


def _too_long(words: tuple[Word, ...]) -> bool:
    return _length(words) > MAX_SECONDS or len(words) > MAX_WORDS


def _short(piece: Piece) -> bool:
    return _length(piece.words) < MIN_SECONDS


class MergeShortOrSplitLong(PipelineHandler):
    def applies_to(self, context: PipelineContext) -> bool:
        return any(piece.words for piece in context.pieces)

    def process(self, context: PipelineContext) -> None:
        result: list[Piece] = []
        for piece in self._merged(context.pieces):
            result.extend(self._split(piece, context))
        context.pieces = result

    @staticmethod
    def _merged(pieces: list[Piece]) -> list[Piece]:
        """Join a short piece to the next one, unless the result would be too long."""
        result: list[Piece] = []
        for piece in pieces:
            previous = result[-1] if result else None
            if previous and previous.words and piece.words and _short(previous):
                words = previous.words + piece.words
                in_order = previous.words[-1].start_seconds <= piece.words[0].start_seconds
                if in_order and not _too_long(words):
                    result[-1] = piece_from_words(words, previous.start_seconds, piece.end_seconds)
                    continue
            result.append(piece)
        return result

    def _split(self, piece: Piece, context: PipelineContext) -> list[Piece]:
        if not piece.words or not _too_long(piece.words):
            return [piece]
        cut = self._cut_point(piece.words)
        if cut is None:
            context.warnings.append("a long sentence has no safe place to cut; kept whole")
            return [piece]
        parts = (piece.words[:cut], piece.words[cut:])
        return [
            small
            for words in parts
            for small in self._split(
                piece_from_words(words, piece.start_seconds, piece.end_seconds), context
            )
        ]

    @staticmethod
    def _cut_point(words: tuple[Word, ...]) -> int | None:
        """Index of the first word of the second part: the comma nearest the middle,
        otherwise the longest pause. Neither part may become too short."""
        candidates = [
            i
            for i in range(1, len(words))
            if _length(words[:i]) >= MIN_SECONDS and _length(words[i:]) >= MIN_SECONDS
        ]
        commas = [i for i in candidates if words[i - 1].text.rstrip().endswith(_COMMAS)]
        if commas:
            return min(commas, key=lambda i: abs(i - len(words) / 2))

        def pause(i: int) -> float:
            return round(words[i].start_seconds - words[i - 1].end_seconds, 3)

        longest = max(candidates, key=pause, default=None)
        return longest if longest is not None and pause(longest) > 0 else None
