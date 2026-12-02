"""MediaPreparer port: what the worker needs from media ingestion (B).

Ports & Adapters, driven side. The consumer (C's handler) defines the port in
the shape it needs, and B's code is plugged in behind it by an adapter. The
handler therefore never imports B's factory, sources or FFmpeg wrapper: it can
be built and tested with `FakeMediaPreparer` while B's work is still in review,
and a rename on B's side only touches the adapter.

It lives in the application layer, next to `CommandQueue`, because it takes a
`Lesson` and returns what one use case needs; it is not a domain concept.
"""

import math
from abc import ABC, abstractmethod
from dataclasses import dataclass

from app.domain.entities.lesson import Lesson
from app.domain.exceptions import MediaPreparationError
from app.domain.ports.media_source import MediaFile
from app.domain.ports.transcriber import TranscriptSegment


@dataclass(frozen=True)
class PreparedMedia:
    """Normalized audio (16 kHz mono, agreed with B), its length, optional captions.

    `captions` is None when the source has none. Times are in seconds.
    """

    audio: MediaFile
    duration_seconds: float
    captions: tuple[TranscriptSegment, ...] | None = None

    def __post_init__(self) -> None:
        if not math.isfinite(self.duration_seconds) or self.duration_seconds < 0:
            # Bad metadata will not fix itself on a retry.
            raise MediaPreparationError(
                f"Impossible media duration: {self.duration_seconds!r}", permanent=True
            )

    @property
    def has_timed_captions(self) -> bool:
        """True when the job can skip transcription and go straight to segmenting."""
        return bool(self.captions)


class MediaPreparer(ABC):
    @abstractmethod
    async def prepare(self, lesson: Lesson) -> PreparedMedia:
        """Fetch and normalize the lesson's media.

        Raises `MediaPreparationError`; `permanent=True` when retrying cannot help.
        """
