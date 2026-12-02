"""AlignTimestamps: a sentence starts with its first word and ends with its last one.

A piece without words keeps the times of its segment.
"""

from dataclasses import replace

from app.application.pipeline.context import Piece, PipelineContext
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
        return replace(
            piece,
            start_seconds=piece.words[0].start_seconds,
            end_seconds=piece.words[-1].end_seconds,
        )
