"""Port for speech-to-text. Decorators (cache, logging) wrap this interface."""

import math
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from app.domain.ports.media_source import MediaFile


@dataclass(frozen=True)
class TranscriptionOptions:
    """What the caller wants from a transcription.

    `language` is normalised here rather than at each call site: an empty or
    blank string means "the user did not pick one", which is what `None`
    already means, and a transcriber must not have to tell the two apart.
    Whisper rejects "" as an unsupported code, so leaving it through would turn
    an empty database column into a failed job.

    Case is folded because BCP 47 language tags are case-insensitive: "EN" and
    "en" are the same request and must not become two cache entries. `Email`
    does the same thing for the same reason.
    """

    language: str | None = None
    with_timestamps: bool = False

    def __post_init__(self) -> None:
        if self.language is None:
            return
        cleaned = self.language.strip().lower()
        # frozen=True, so assignment goes through object.__setattr__, the same
        # way `Email` normalises itself.
        object.__setattr__(self, "language", cleaned or None)


@dataclass(frozen=True)
class TranscriptWord:
    """One word with its own timing, as Whisper reports it.

    `text` keeps the leading space the provider returns (" world"), so joining
    a segment's words with `"".join(...)` reproduces the segment text. Trimming
    it here would be wrong twice over: the caller could not tell where a word
    boundary was, and a language written without spaces between words would
    gain some.
    """

    text: str
    start_seconds: float
    end_seconds: float


@dataclass(frozen=True)
class TranscriptSegment:
    """A segment, and optionally the timing of each word inside it.

    `words` lives on the segment rather than beside it on the result so that
    dropping a segment drops its words with it: a caller that filters out a
    `[music]` segment must not be left holding its words.

    It defaults to empty because not every transcriber can produce word
    timings, and `()` says "this one did not" without a second flag. Empty is
    therefore a valid value, not a missing one, and callers that need the
    timings check for themselves rather than assuming.
    """

    text: str
    start_seconds: float
    end_seconds: float
    words: tuple[TranscriptWord, ...] = ()


@dataclass(frozen=True)
class TranscriptionResult:
    text: str
    language: str
    duration_seconds: float
    segments: list[TranscriptSegment] = field(default_factory=list)


@dataclass(frozen=True)
class TranscriptionProgress:
    """How far a running transcription has got (issue #60).

    Measured in seconds of audio, not in "segment 12 of 28": Whisper yields its
    segments lazily and never says how many there will be, but it does know the
    audio's length up front and each segment's end time. `segments_done` is
    there for the message a caller wants to show; `fraction` is what moves a
    progress bar.
    """

    processed_seconds: float
    total_seconds: float
    segments_done: int

    @property
    def fraction(self) -> float:
        """0.0 to 1.0, and never an error.

        A provider can report a zero or broken duration, or a segment that ends
        past the end of the audio. Progress is a display value, so those become
        0.0 and 1.0 here instead of a ZeroDivisionError or a bar at 104%.
        """
        total, done = self.total_seconds, self.processed_seconds
        if not (math.isfinite(total) and math.isfinite(done)) or total <= 0:
            return 0.0
        return min(1.0, max(0.0, done / total))


# Awaited on the caller's event loop, once per segment, in order. It is not part
# of `TranscriptionOptions` on purpose: the options are a value that goes into
# the cache key, and who is listening does not change the transcript.
type TranscriptionProgressCallback = Callable[[TranscriptionProgress], Awaitable[None]]


class TranscriberPort(ABC):
    """Implemented by the real provider and by every decorator around it."""

    @property
    @abstractmethod
    def fingerprint(self) -> str:
        """Identifies whatever produced a transcript: "whisper:base", "fake:v1".

        It goes into the cache key, so anything that changes the output has to
        change this too: the engine, the model, the post-processing version.
        Without it, switching TRANSCRIBER_PROVIDER from fake to whisper keeps
        serving the fake transcript for a whole TTL.

        Abstract on purpose rather than defaulting to the class name: a default
        would let an implementation forget, and the result is a wrong cache hit,
        which is silent. A decorator forwards the value of what it wraps.
        """

    @abstractmethod
    async def transcribe(
        self,
        media: MediaFile,
        options: TranscriptionOptions | None = None,
        on_progress: TranscriptionProgressCallback | None = None,
    ) -> TranscriptionResult:
        """Turn audio into text, with optional per-segment timestamps.

        `on_progress` is best effort, and the rules are the same for every
        implementation so a caller can rely on them:
        - it may be called any number of times, including never (a cache hit
          has nothing to wait for, so it reports nothing);
        - a callback that raises or hangs costs that one report, never the
          transcription;
        - nothing is reported after `transcribe` has returned or been cancelled.
        A decorator passes it on to what it wraps.
        """
