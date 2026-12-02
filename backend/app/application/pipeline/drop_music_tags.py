"""DropMusicTags: remove sound labels such as "[music]" from the transcript.

This is about labels in the text; filtering noise out of the audio is another matter.
Only labels on a known list are removed, so brackets around real speech survive.
"""

import re
from dataclasses import replace

from app.application.pipeline.context import Piece, PipelineContext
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


def _has_content(text: str) -> bool:
    return any(char.isalnum() for char in text)


def _squeezed(text: str) -> str:
    return "".join(text.split())


class DropMusicTags(PipelineHandler):
    def process(self, context: PipelineContext) -> None:
        kept = (self._without_tags(piece, context) for piece in context.pieces)
        context.pieces = [piece for piece in kept if _has_content(piece.text)]

    @staticmethod
    def _without_tags(piece: Piece, context: PipelineContext) -> Piece:
        text = strip_tags(piece.text)
        words = tuple(word for word in piece.words if strip_tags(word.text))
        if words and _squeezed("".join(w.text for w in words)) != _squeezed(text):
            # Sentences are rebuilt from words, so words must say the same as the text.
            context.warnings.append("words do not match their segment; using segment timing")
            words = ()
        return replace(piece, text=text, words=words)
