"""ReadLessonMedia: hand back the stored audio of a lesson the caller may read.

Why this exists: the practice player needs the original audio. Without it the
frontend falls back to reading the sentence aloud with the browser's speech
synthesis -- which, for a dictation app, means the learner hears a robot recite
the answer instead of the recording they are supposed to transcribe.

Three rules, in this order:

1. **Who may read it** is the same question `GET /lessons/{id}` already answers,
   so this use case reuses `_readable`: the owner, an admin, or anyone when the
   lesson is public; everything else is 404, never 403, so a private lesson's
   existence does not leak.
2. **Whose folder the file is in** is the *owner's*, not the caller's. A public
   lesson is served to strangers, and its bytes still live under
   `<media_root>/<owner_id>/`. Validating against the caller would make every
   public lesson unplayable; validating against the owner is what ties the file
   to the row.
3. **Where the bytes are depends on the source.** A `local_file` lesson has the
   upload itself at `media_path`. A `youtube` or `podcast` lesson keeps a URL
   there, and its playback copy is at a *derived* path the worker wrote and this
   use case recomputes -- `<owner_id>/<lesson_id>.<ext>`, so neither side had to
   record it. When no such file exists (the lesson was never processed, or was
   processed by a worker built before the copy was kept) that is
   `MediaNotStoredError` (409), not a 404: the lesson is real, it just has
   nothing stored to send.
"""

from __future__ import annotations

from uuid import UUID

from app.application.ports.media_storage import MediaStoragePort, StoredMedia
from app.application.use_cases.manage_lessons import _OwnedLessonLoader
from app.domain.entities.lesson import Lesson
from app.domain.exceptions import MediaNotFoundError, MediaNotStoredError
from app.domain.ports.media_source import ALLOWED_MEDIA_MIME_TYPES
from app.domain.repositories.lesson_repository import LessonRepository
from app.domain.services.media_source_guard import (
    fetched_media_candidates,
    validate_owned_media_path,
)
from app.domain.value_objects.source_type import SourceType

_FALLBACK_MIME_TYPE = "application/octet-stream"


class ReadLessonMedia(_OwnedLessonLoader):
    """Resolve a readable lesson to an open stream over its stored media."""

    def __init__(self, lessons: LessonRepository, storage: MediaStoragePort) -> None:
        super().__init__(lessons)
        self._storage = storage

    async def execute(
        self, lesson_id: UUID, user_id: UUID, is_admin: bool = False
    ) -> tuple[StoredMedia, str]:
        """Return the open stream and the MIME type to serve it as."""
        lesson = await self._readable(lesson_id, user_id, is_admin)

        if lesson.source_type is not SourceType.LOCAL_FILE:
            return await self._open_fetched(lesson)

        # Raises InvalidMediaError (400) for a row whose path was tampered with
        # or belongs to another owner. The storage adapter checks the path too;
        # this check is the one that knows *whose* folder it must be in.
        relative_path = validate_owned_media_path(lesson.owner_id, lesson.media_path)

        stored = await self._storage.open_stream(relative_path)
        return stored, _mime_type_for(stored.filename)

    async def _open_fetched(self, lesson: Lesson) -> tuple[StoredMedia, str]:
        """Open the playback copy the worker kept for a lesson fetched from a URL.

        The extension is the one thing not derivable -- it came from the remote
        server's content type -- so every path the writer could have produced is
        tried. `MediaNotFoundError` from a miss is expected control flow here,
        not a failure; only running out of candidates is an answer.
        """
        for relative_path in fetched_media_candidates(lesson.owner_id, lesson.id):
            try:
                stored = await self._storage.open_stream(relative_path)
            except MediaNotFoundError:
                continue
            return stored, _mime_type_for(stored.filename)

        raise MediaNotStoredError(
            "No audio is stored for this lesson; it was processed from a URL and the "
            "playback copy is not on this server"
        )


def _mime_type_for(filename: str) -> str:
    """Map the stored extension onto the MIME types ingestion already allows.

    Deliberately not `mimetypes.guess_type`: that reads the host's registry, so
    the same lesson could be served as `audio/mpeg` on CI and something else on
    a developer's machine. `ALLOWED_MEDIA_MIME_TYPES` is the list upload
    validates against, so serving from it cannot disagree with what was let in.
    """
    _, _, extension = filename.rpartition(".")
    return ALLOWED_MEDIA_MIME_TYPES.get(extension.lower(), _FALLBACK_MIME_TYPE)
