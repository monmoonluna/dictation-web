"""ValidateTimestamps: the last gate. Only 0 <= start < end <= duration gets through.

Stricter than the Sentence entity, which accepts start == end and NaN. Times that stick
out are cut to the audio. A piece of no length (start == end, as a subtitle cue can be)
inside the audio is stretched up to the next start: at least half a second, at most one.
A piece with nothing left is dropped with a warning.
"""

import math
from bisect import bisect_right

from app.application.pipeline.context import Piece, PipelineContext
from app.application.pipeline.handler import PipelineHandler
from app.domain.entities.sentence import Sentence

EMPTY_SPAN_MIN_SECONDS = 0.5  # shorter cannot be heard, even if it then overlaps
EMPTY_SPAN_MAX_SECONDS = 1.0


class ValidateTimestamps(PipelineHandler):
    def process(self, context: PipelineContext) -> None:
        valid: list[tuple[float, float, str]] = []
        starts = sorted(  # of the pieces that can be kept: the others bound nothing
            p.start_seconds
            for p in context.pieces
            if math.isfinite(p.start_seconds)
            and math.isfinite(p.end_seconds)
            and p.start_seconds <= p.end_seconds
        )
        for piece in context.pieces:
            span = self._span(piece, context.duration_seconds, starts)
            if span is None:
                context.warnings.append("dropped a piece with unusable times")
            else:
                valid.append((*span, piece.text))
        valid.sort(key=lambda item: item[0])  # by start; equal starts keep their order
        context.sentences = [
            Sentence(index, text, start, end) for index, (start, end, text) in enumerate(valid)
        ]

    @staticmethod
    def _span(piece: Piece, duration: float, starts: list[float]) -> tuple[float, float] | None:
        if not (math.isfinite(piece.start_seconds) and math.isfinite(piece.end_seconds)):
            return None
        start = max(0.0, piece.start_seconds)
        end = min(duration, piece.end_seconds)
        if piece.start_seconds == piece.end_seconds >= 0:
            # The text is real; only its length is missing. Give it room, never past
            # the audio. Before the audio there is no honest place for it.
            # A trade-off, not a bug, reached only by input of no length: when the next
            # piece starts within the half second the two overlap, and playing this one
            # lets some of the next be heard. Stopping at that start could leave a clip
            # too short to hear.
            i = bisect_right(starts, start)
            following = starts[i] if i < len(starts) else math.inf
            room = max(following, start + EMPTY_SPAN_MIN_SECONDS)
            end = min(start + EMPTY_SPAN_MAX_SECONDS, room, duration)
        return (start, end) if start < end else None
