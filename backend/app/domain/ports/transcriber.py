"""Port for speech-to-text. Decorators (cache, logging) wrap this interface."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from app.domain.ports.media_source import MediaFile


@dataclass(frozen=True)
class TranscriptionOptions:
    language: str | None = None
    with_timestamps: bool = False


@dataclass(frozen=True)
class TranscriptSegment:
    text: str
    start_seconds: float
    end_seconds: float


@dataclass(frozen=True)
class TranscriptionResult:
    text: str
    language: str
    duration_seconds: float
    segments: list[TranscriptSegment] = field(default_factory=list)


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
    ) -> TranscriptionResult:
        """Turn audio into text, with optional per-segment timestamps."""
