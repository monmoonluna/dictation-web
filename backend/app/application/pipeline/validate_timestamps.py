"""ValidateTimestamps: the last gate. Only 0 <= start < end <= duration gets through.

Stricter than the Sentence entity, which accepts start == end and NaN. Times that stick
out are cut to the audio; a piece with nothing left is dropped with a warning.
"""

import math

from app.application.pipeline.context import Piece, PipelineContext
from app.application.pipeline.handler import PipelineHandler
from app.domain.entities.sentence import Sentence


class ValidateTimestamps(PipelineHandler):
    def process(self, context: PipelineContext) -> None:
        valid: list[tuple[float, float, str]] = []
        for piece in context.pieces:
            span = self._span(piece, context.duration_seconds)
            if span is None:
                context.warnings.append("dropped a piece with unusable times")
            else:
                valid.append((*span, piece.text))
        valid.sort(key=lambda item: item[0])  # by start; equal starts keep their order
        context.sentences = [
            Sentence(index, text, start, end) for index, (start, end, text) in enumerate(valid)
        ]

    @staticmethod
    def _span(piece: Piece, duration: float) -> tuple[float, float] | None:
        if not (math.isfinite(piece.start_seconds) and math.isfinite(piece.end_seconds)):
            return None
        start = max(0.0, piece.start_seconds)
        end = min(duration, piece.end_seconds)
        return (start, end) if start < end else None
