"""UploadLesson: one-step validated upload + local_file lesson registration.

Coordinates three collaborators:
1. Pure domain validation (`media_validation`) and path issuance (`issue_local_media_path`)
   so invalid uploads fail before touching storage.
2. `MediaStoragePort` to stream bytes atomically under `<media_root>/<owner_id>/<uuid>.<ext>`.
3. `CreateLesson` + `UnitOfWork.commit()` to persist the `draft` lesson row; if either fails,
   both the DB transaction and the newly written file are rolled back without masking the error.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from uuid import UUID

from app.application.ports.media_storage import MediaStoragePort
from app.application.ports.unit_of_work import UnitOfWork
from app.application.use_cases.manage_lessons import CreateLesson, CreateLessonCommand
from app.domain.entities.lesson import Lesson
from app.domain.exceptions import InvalidLessonError, InvalidMediaError, MediaTooLargeError
from app.domain.services.media_source_guard import issue_local_media_path
from app.domain.services.media_validation import (
    HEADER_READ_BYTES,
    extract_media_format,
    validate_media_magic_bytes,
)
from app.domain.value_objects.lesson_level import LessonLevel
from app.domain.value_objects.source_type import SourceType

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class UploadLessonCommand:
    user_id: UUID
    title: str
    filename: str
    chunks: AsyncIterator[bytes]
    language: str = "en"
    level: LessonLevel | None = None
    tags: list[str] = field(default_factory=list)


async def _prepend_prefix(prefix: bytes, rest: AsyncIterator[bytes]) -> AsyncIterator[bytes]:
    if prefix:
        yield prefix
    async for chunk in rest:
        if chunk:
            yield chunk


class UploadLesson:
    """Validate an uploaded media stream, persist it atomically, and create a draft lesson."""

    def __init__(
        self,
        create_lesson: CreateLesson,
        storage: MediaStoragePort,
        uow: UnitOfWork,
        *,
        max_size_bytes: int,
    ) -> None:
        if max_size_bytes <= 0:
            raise ValueError("max_size_bytes must be a positive integer")
        self._create_lesson = create_lesson
        self._storage = storage
        self._uow = uow
        self._max_size_bytes = max_size_bytes

    async def execute(self, command: UploadLessonCommand) -> Lesson:
        if not command.title.strip():
            raise InvalidLessonError("A lesson needs a title")

        fmt = extract_media_format(command.filename)

        prefix = bytearray()
        async for chunk in command.chunks:
            if not chunk:
                continue
            prefix.extend(chunk)
            if len(prefix) > self._max_size_bytes:
                raise MediaTooLargeError(
                    f"Media file size exceeds limit ({self._max_size_bytes} bytes)"
                )
            if len(prefix) >= HEADER_READ_BYTES:
                break

        if not prefix:
            raise InvalidMediaError("Media file cannot be empty")

        validate_media_magic_bytes(fmt, bytes(prefix[:HEADER_READ_BYTES]))

        relative_path = issue_local_media_path(command.user_id, fmt)
        await self._storage.save_stream(
            relative_path,
            _prepend_prefix(bytes(prefix), command.chunks),
            max_size_bytes=self._max_size_bytes,
        )

        try:
            lesson = await self._create_lesson.execute(
                CreateLessonCommand(
                    user_id=command.user_id,
                    title=command.title,
                    source_type=SourceType.LOCAL_FILE,
                    media_path=relative_path,
                    language=command.language,
                    level=command.level,
                    tags=command.tags,
                )
            )
            await self._uow.commit()
            return lesson
        except BaseException:
            try:
                await self._uow.rollback()
            except Exception:
                logger.warning("Failed to rollback transaction after upload error", exc_info=True)
            try:
                await self._storage.delete(relative_path)
            except Exception:
                logger.warning(
                    "Failed to delete orphan uploaded media %r during rollback",
                    relative_path,
                    exc_info=True,
                )
            raise
