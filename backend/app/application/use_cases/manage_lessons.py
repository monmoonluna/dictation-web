"""Lesson library use cases (task 6.1-6.4).

Every use case that touches one lesson takes the caller's `user_id`, so the
ownership rule lives here rather than being re-implemented in each endpoint.

The rule, from `docs/api-contract.md`: a lesson the caller may not see raises
`LessonNotFoundError` (404), never a forbidden error (403). A 403 would confirm
that the id exists.
"""

import logging
from dataclasses import dataclass, field
from uuid import UUID

from app.application.ports.media_storage import MediaStoragePort
from app.application.ports.unit_of_work import UnitOfWork
from app.domain.entities.audit_entry import AuditEntry
from app.domain.entities.lesson import Lesson
from app.domain.exceptions import (
    ForbiddenError,
    InvalidLessonError,
    LessonNotFoundError,
)
from app.domain.repositories.audit_log import AuditLog
from app.domain.repositories.lesson_repository import (
    LessonPage,
    LessonQuery,
    LessonRepository,
)
from app.domain.services.media_source_guard import (
    fetched_media_candidates,
    validate_owned_media_path,
    validate_remote_media_url,
)
from app.domain.value_objects.audit_action import AuditAction
from app.domain.value_objects.lesson_level import LessonLevel
from app.domain.value_objects.lesson_status import LessonStatus
from app.domain.value_objects.lesson_visibility import LessonVisibility
from app.domain.value_objects.source_type import SourceType

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ListLessonsCommand:
    user_id: UUID
    search: str | None = None
    status: LessonStatus | None = None
    level: LessonLevel | None = None
    tags: tuple[str, ...] = ()
    limit: int = 20
    offset: int = 0


@dataclass(frozen=True)
class UpdateLessonCommand:
    lesson_id: UUID
    user_id: UUID
    title: str | None = None
    level: LessonLevel | None = None
    tags: list[str] | None = None
    # `None` means "not sent"; the two flags below separate that from an
    # explicit clear, which `None` alone cannot express.
    level_sent: bool = False
    tags_sent: bool = False


@dataclass(frozen=True)
class CreateLessonCommand:
    user_id: UUID
    title: str
    source_type: SourceType
    media_path: str
    language: str = "en"
    level: LessonLevel | None = None
    tags: list[str] = field(default_factory=list)


class _OwnedLessonLoader:
    """Shared loading rules. Subclassed so the 404-not-403 rule is written once."""

    def __init__(self, lessons: LessonRepository) -> None:
        self._lessons = lessons

    async def _readable(self, lesson_id: UUID, user_id: UUID, is_admin: bool = False) -> Lesson:
        lesson = await self._lessons.find_by_id(lesson_id)
        if lesson is None or not lesson.is_readable_by(user_id, is_admin):
            raise LessonNotFoundError("Lesson not found")
        return lesson

    async def _owned(self, lesson_id: UUID, user_id: UUID, is_admin: bool = False) -> Lesson:
        lesson = await self._lessons.find_by_id(lesson_id)
        if lesson is None or not lesson.is_readable_by(user_id, is_admin):
            raise LessonNotFoundError("Lesson not found")
        if not (is_admin or lesson.is_owned_by(user_id)):
            # Readable but not writable: the caller knows it exists because it
            # is public, so 403 leaks nothing here.
            raise ForbiddenError("Only the owner can change this lesson")
        return lesson


class ListLessons(_OwnedLessonLoader):
    async def execute(self, command: ListLessonsCommand) -> LessonPage:
        """The caller's own lessons, whatever their visibility."""
        return await self._lessons.search(
            LessonQuery(
                owner_id=command.user_id,
                search=command.search,
                status=command.status,
                level=command.level,
                tags=command.tags,
                limit=command.limit,
                offset=command.offset,
            )
        )


class ListPublicLessons(_OwnedLessonLoader):
    async def execute(self, command: ListLessonsCommand) -> LessonPage:
        """Approved lessons from everyone. `pending_review` stays hidden."""
        return await self._lessons.search(
            LessonQuery(
                visibility=LessonVisibility.PUBLIC,
                search=command.search,
                status=command.status,
                level=command.level,
                tags=command.tags,
                limit=command.limit,
                offset=command.offset,
            )
        )


class GetLesson(_OwnedLessonLoader):
    async def execute(self, lesson_id: UUID, user_id: UUID, is_admin: bool = False) -> Lesson:
        return await self._readable(lesson_id, user_id, is_admin)


class CreateLesson(_OwnedLessonLoader):
    """The one way a lesson row comes to exist, for every caller.

    Issue #49: `POST /lessons` (JSON) only carries a URL; a `local_file` lesson
    is created by the upload endpoint, which stores the file and passes the
    `media_path` it got from `issue_local_media_path`. The source is checked
    here and not only in the request schema, so a second caller cannot skip it.
    """

    async def execute(self, command: CreateLessonCommand) -> Lesson:
        if command.source_type is SourceType.LOCAL_FILE:
            validate_owned_media_path(command.user_id, command.media_path)
        else:
            validate_remote_media_url(command.media_path)
        lesson = Lesson.create(
            owner_id=command.user_id,
            title=command.title,
            source_type=command.source_type,
            media_path=command.media_path,
            language=command.language,
        )
        lesson.set_level(command.level)
        lesson.set_tags(command.tags)
        return await self._lessons.save(lesson)


class UpdateLesson(_OwnedLessonLoader):
    async def execute(self, command: UpdateLessonCommand) -> Lesson:
        lesson = await self._owned(command.lesson_id, command.user_id)

        changes: dict[str, object] = {}
        if command.title is not None:
            lesson.rename(command.title)
            changes["title"] = lesson.title
        if command.level_sent:
            lesson.set_level(command.level)
            changes["level"] = lesson.level
        if command.tags_sent:
            lesson.set_tags(command.tags or [])
            changes["tags"] = lesson.tags

        if not changes:
            return lesson
        return await self._lessons.update(lesson.id, changes)


class SetVisibility(_OwnedLessonLoader):
    async def execute(
        self,
        lesson_id: UUID,
        user_id: UUID,
        visibility: LessonVisibility,
        is_admin: bool = False,
    ) -> Lesson:
        lesson = await self._owned(lesson_id, user_id, is_admin)

        if visibility is LessonVisibility.PRIVATE:
            lesson.unpublish()
        elif visibility is LessonVisibility.PENDING_REVIEW:
            lesson.publish(needs_review=True)
        elif is_admin:
            # Only an admin may go straight to public; task 7.2 is the queue a
            # normal user has to go through.
            lesson.publish(needs_review=False)
        else:
            raise InvalidLessonError("A lesson must be reviewed before it becomes public")

        return await self._lessons.update(lesson.id, {"visibility": lesson.visibility})


class DeleteLesson(_OwnedLessonLoader):
    def __init__(
        self,
        lessons: LessonRepository,
        storage: MediaStoragePort | None = None,
        uow: UnitOfWork | None = None,
        audit: AuditLog | None = None,
    ) -> None:
        super().__init__(lessons)
        self._storage = storage
        self._uow = uow
        self._audit = audit

    async def execute(
        self,
        lesson_id: UUID,
        user_id: UUID,
        actor_email: str | None = None,
        is_admin: bool = False,
    ) -> None:
        lesson = await self._lessons.lock(lesson_id)
        if lesson is None or not lesson.is_readable_by(user_id, is_admin):
            raise LessonNotFoundError("Lesson not found")
        if not (is_admin or lesson.is_owned_by(user_id)):
            raise ForbiddenError("Only the owner can change this lesson")

        await self._lessons.delete(lesson.id)
        if self._audit is not None:
            await self._audit.record(
                AuditEntry.of(
                    AuditAction.LESSON_DELETED,
                    actor_id=user_id,
                    actor_email=actor_email,
                    target_id=lesson.id,
                    target_label=lesson.title,
                    details={"owner_id": str(lesson.owner_id)},
                )
            )
        if self._uow is not None:
            # Commit the SQL DELETE before unlinking the file on disk so a
            # failed commit never leaves a live lesson row pointing at a
            # deleted media file.
            await self._uow.commit()
        if self._storage is None:
            return
        if lesson.source_type is SourceType.LOCAL_FILE:
            await self._unlink(lesson.media_path, lesson.id)
            return
        # A lesson fetched from a URL has a playback copy under a derived name.
        # The extension is not recorded anywhere, so every name the worker could
        # have written is unlinked; `delete` is idempotent, so the misses cost
        # nothing. Skipping this would leave a file no request can ever reach
        # again, because its only key was the lesson row just deleted.
        for relative_path in fetched_media_candidates(lesson.owner_id, lesson.id):
            await self._unlink(relative_path, lesson.id)

    async def _unlink(self, relative_path: str, lesson_id: UUID) -> None:
        """Delete one stored file, never failing the delete that asked for it.

        The lesson row is already gone and committed. Raising here would answer
        a successful deletion with a 500.
        """
        if self._storage is None:
            return
        try:
            await self._storage.delete(relative_path)
        except Exception:
            logger.warning(
                "Failed to delete media file %r for deleted lesson %s",
                relative_path,
                lesson_id,
                exc_info=True,
            )
