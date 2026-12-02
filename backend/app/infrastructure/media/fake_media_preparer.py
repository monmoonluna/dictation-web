"""A MediaPreparer that needs no file, no FFmpeg and none of B's code.

Same idea as `FakeTranscriber` and `FakeCommandQueue`: C's handler is built and
tested against it, and the worker can run with it until B's ingestion is merged.
"""

from uuid import UUID

from app.application.ports.media_preparer import MediaPreparer, PreparedMedia
from app.domain.entities.lesson import Lesson
from app.domain.ports.media_source import MediaFile

DEFAULT_PREPARED = PreparedMedia(
    audio=MediaFile(buffer=b"fake-16khz-mono-wav", mime_type="audio/wav", filename="fake.wav"),
    duration_seconds=12.0,
)


class FakeMediaPreparer(MediaPreparer):
    def __init__(
        self,
        prepared: PreparedMedia = DEFAULT_PREPARED,
        *,
        error: Exception | None = None,
    ) -> None:
        self._prepared = prepared
        self._error = error
        self.prepared_lessons: list[UUID] = []  # every lesson asked for, for tests

    async def prepare(self, lesson: Lesson) -> PreparedMedia:
        self.prepared_lessons.append(lesson.id)
        if self._error is not None:
            raise self._error
        return self._prepared
