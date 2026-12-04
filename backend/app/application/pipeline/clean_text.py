"""CleanText: make the text storable and tidy."""

import unicodedata
from dataclasses import replace

from app.application.pipeline.context import Piece, PipelineContext, Word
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
        cleaned: list[Piece] = []
        space = False  # carried over segments too: a sentence may run over two of them
        for piece in context.pieces:
            words, space = self._words(piece.words, space)
            cleaned.append(replace(piece, text=clean(piece.text), words=words))
        context.pieces = [piece for piece in cleaned if piece.text]

    @staticmethod
    def _words(words: tuple[Word, ...], space: bool) -> tuple[tuple[Word, ...], bool]:
        """`space`: one is waiting. Ending a word, or alone, it belongs to the next word."""
        result: list[Word] = []
        for word in words:
            space = space or word.text[:1].isspace()
            if text := clean(word.text):
                result.append(replace(word, text=(" " if space else "") + text))
                space = word.text[-1:].isspace()
        return tuple(result), space
