"""MergeShortCaptions: a caption cue too short to hear, and cut mid-sentence, joins its neighbour.

Captions carry no word times, so MergeShortOrSplitLong skips them. Automatic captions
(YouTube) also have no punctuation, and cut where the screen line ends: one cue can last
a hundredth of a second. This step is the same idea, on cue times alone: only cues
without words, only joined to the next cue (or, at the end, the one before), never
across a pause, never into a clip that is too long. A short cue that ends a sentence
("Yes.") is a whole sentence already and stays.
"""

from app.application.pipeline.context import Piece, PipelineContext
from app.application.pipeline.handler import PipelineHandler
from app.application.pipeline.merge_short_or_split_long import MAX_SECONDS, MAX_WORDS, MIN_SECONDS
from app.application.pipeline.split_sentences import _CLOSERS, _SENTENCE_END, PAUSE_SECONDS


def _length(piece: Piece) -> float:
    return round(piece.end_seconds - piece.start_seconds, 6)


def _ends_sentence(piece: Piece) -> bool:
    return piece.text.strip().rstrip(_CLOSERS).endswith(_SENTENCE_END)


def _unfinished_and_short(piece: Piece) -> bool:
    return not piece.words and _length(piece) < MIN_SECONDS and not _ends_sentence(piece)


def _joined(first: Piece, second: Piece) -> Piece | None:
    """The two as one, or None: word times present, out of order, a pause between them,
    or too long (by time or by words) once joined."""
    if first.words or second.words:
        return None
    gap = round(second.start_seconds - first.end_seconds, 3)
    if gap < 0 or gap >= PAUSE_SECONDS:
        return None
    text = f"{first.text.strip()} {second.text.strip()}"
    if second.end_seconds - first.start_seconds > MAX_SECONDS or len(text.split()) > MAX_WORDS:
        return None
    return Piece(text, first.start_seconds, second.end_seconds)


class MergeShortCaptions(PipelineHandler):
    def applies_to(self, context: PipelineContext) -> bool:
        return any(not piece.words for piece in context.pieces)

    def process(self, context: PipelineContext) -> None:
        result: list[Piece] = []
        for piece in context.pieces:
            # A short unfinished cue waits in `result[-1]` for its next cue.
            if result and _unfinished_and_short(result[-1]) and (j := _joined(result[-1], piece)):
                result[-1] = j
            else:
                result.append(piece)
        # A short unfinished cue left at the very end has no next cue: join the one before.
        if (
            len(result) > 1
            and _unfinished_and_short(result[-1])
            and (joined := _joined(result[-2], result[-1]))
        ):
            result[-2:] = [joined]
        context.pieces = result
