"""CleanText: make the text storable and tidy."""

import unicodedata
from dataclasses import replace

from app.application.pipeline.context import PipelineContext, Word
from app.application.pipeline.handler import PipelineHandler

# Control characters (NUL above all) and lone surrogates cannot be stored by PostgreSQL:
# left in, every retry of the save would fail and the job would stay SEGMENTING.
_UNSTORABLE = {"Cc", "Cs"}
_INVISIBLE = {"​", "﻿"}  # zero-width space, byte-order mark


def clean(text: str) -> str:
    kept = "".join(
        char
        for char in unicodedata.normalize("NFC", text)
        if char.isspace()
        or (char not in _INVISIBLE and unicodedata.category(char) not in _UNSTORABLE)
    )
    return " ".join(kept.split())


class CleanText(PipelineHandler):
    def process(self, context: PipelineContext) -> None:
        cleaned = (
            replace(p, text=clean(p.text), words=self._words(p.words)) for p in context.pieces
        )
        context.pieces = [piece for piece in cleaned if piece.text]

    @staticmethod
    def _words(words: tuple[Word, ...]) -> tuple[Word, ...]:
        return tuple(
            replace(word, text=(" " if word.text[:1].isspace() else "") + text)
            for word in words
            if (text := clean(word.text))
        )
