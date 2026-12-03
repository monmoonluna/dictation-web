"""DropMusicTags: remove sound labels such as "[music]" from the transcript.

This is about labels in the text; filtering noise out of the audio is another matter.
Only labels on a known list are removed, so brackets around real speech survive.
"""

import re
from dataclasses import replace

from app.application.pipeline.context import Piece, PipelineContext, Word, has_speech
from app.application.pipeline.handler import PipelineHandler

_LABELS = (
    "music|music playing|background music|applause|laughter|laughs|laughing|cheering|cheers"
    "|silence|noise|inaudible|blank[_ ]audio|âm nhạc|vỗ tay|tiếng cười"
)
_TAG = re.compile(
    rf"\[\s*(?:{_LABELS})\s*\]|\(\s*(?:{_LABELS})\s*\)|\*\s*(?:{_LABELS})\s*\*|[♪♫♬♩]+",
    re.IGNORECASE,
)


def strip_tags(text: str) -> str:
    return " ".join(_TAG.sub(" ", text).split())


def strip_tags_from_words(
    words: tuple[Word, ...], gap: bool = False
) -> tuple[tuple[Word, ...], bool]:
    """Labels are found in the joined text, because one may lie across several words or
    touch a spoken one. A word left with nothing is dropped; the others keep their times.
    `gap`: a label (or a space) came just before; returned for the next segment."""
    joined = "".join(word.text for word in words)
    in_label = {i for match in _TAG.finditer(joined) for i in range(*match.span())}
    result: list[Word] = []
    position = 0
    for word in words:
        kept = "".join(
            " " if position + i in in_label else char for i, char in enumerate(word.text)
        )
        position += len(word.text)
        text = " ".join(kept.split())
        if text:
            space = " " if gap or kept[0].isspace() else ""
            result.append(replace(word, text=space + text))
            gap = False
        gap = gap or kept[-1:].isspace()
    return tuple(result), gap


def _spoken(words: tuple[Word, ...]) -> str:
    return " ".join("".join(word.text for word in words).split())


class DropMusicTags(PipelineHandler):
    def process(self, context: PipelineContext) -> None:
        kept: list[Piece] = []
        gap = False
        for piece in context.pieces:
            # A label may be in the text only, or be a whole segment without words.
            labels = [match.span() for match in _TAG.finditer(piece.text)]
            gap = gap or any(start == 0 for start, _ in labels)
            words, gap = strip_tags_from_words(piece.words, gap)
            gap = gap or any(end == len(piece.text) for _, end in labels)
            piece = self._without_tags(piece, words, context)
            # Timed punctuation may belong to its neighbours: SplitSentences decides.
            # What a label leaves behind does not.
            if has_speech(piece.text) or (piece.words and not labels):
                kept.append(piece)
        context.pieces = kept

    @staticmethod
    def _without_tags(piece: Piece, words: tuple[Word, ...], context: PipelineContext) -> Piece:
        text = strip_tags(piece.text)
        if words and _spoken(words) != text:
            # Sentences are rebuilt from words, so words must say the same as the text.
            context.warnings.append("words do not match their segment; using segment timing")
            words = ()
        return replace(piece, text=text, words=words)
