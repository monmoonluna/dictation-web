"""AlignTimestamps: a sentence starts with its first word and ends when its speech ends.

A piece without words, or whose words span no time, keeps the times of its segment.
"""

from dataclasses import replace

from app.application.pipeline.context import Piece, PipelineContext, last_end
from app.application.pipeline.handler import PipelineHandler


class AlignTimestamps(PipelineHandler):
    def applies_to(self, context: PipelineContext) -> bool:
        return any(piece.words for piece in context.pieces)

    def process(self, context: PipelineContext) -> None:
        context.pieces = [self._aligned(piece) for piece in context.pieces]

    @staticmethod
    def _aligned(piece: Piece) -> Piece:
        if not piece.words:
            return piece
        start, end = piece.words[0].start_seconds, last_end(piece.words)
        if end <= start:
            return piece  # an empty span would make ValidateTimestamps drop the sentence
        return replace(piece, start_seconds=start, end_seconds=end)
