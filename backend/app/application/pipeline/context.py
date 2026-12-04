"""PipelineContext: the one object every step of the segmenting chain shares."""

from collections.abc import Iterable
from dataclasses import dataclass, field

from app.domain.entities.sentence import Sentence
from app.domain.ports.transcriber import TranscriptSegment


@dataclass(frozen=True)
class Word:
    """One spoken word. `text` keeps its leading space (" world"), as Whisper gives it,
    so joining words is right for languages that do not put spaces between them."""

    text: str
    start_seconds: float
    end_seconds: float


@dataclass(frozen=True)
class Piece:
    """A stretch of speech on its way to becoming a Sentence.

    `words` is empty when only segment timing is known. Words live on their piece, so
    dropping a piece (a music tag) drops its words too.
    """

    text: str
    start_seconds: float
    end_seconds: float
    words: tuple[Word, ...] = ()


@dataclass
class PipelineContext:
    duration_seconds: float
    pieces: list[Piece] = field(default_factory=list)
    sentences: list[Sentence] = field(default_factory=list)  # filled by ValidateTimestamps
    warnings: list[str] = field(default_factory=list)  # for the log: never user text

    @classmethod
    def from_segments(
        cls, segments: Iterable[TranscriptSegment], duration_seconds: float
    ) -> "PipelineContext":
        """Transcript and captions enter here alike; captions have no word times."""
        pieces = [
            Piece(
                s.text,
                s.start_seconds,
                s.end_seconds,
                tuple(Word(w.text, w.start_seconds, w.end_seconds) for w in s.words),
            )
            for s in segments
        ]
        return cls(duration_seconds, pieces)


def has_speech(text: str) -> bool:
    """False for punctuation alone, which is nothing to listen to."""
    return any(char.isalnum() for char in text)


def last_end(words: tuple[Word, ...]) -> float:
    """Where the speech ends: usually the last word, but word times may overlap."""
    return max(word.end_seconds for word in words)


def piece_from_words(words: tuple[Word, ...], start_seconds: float, end_seconds: float) -> Piece:
    """The text always comes from the words; the span is settled by AlignTimestamps."""
    return Piece("".join(w.text for w in words).strip(), start_seconds, end_seconds, words)
