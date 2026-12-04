"""Admin use cases (task 7.1-7.4, `docs/api-contract.md` section 4.4).

None of these check the caller's role: the router does, once, with
`require_role(Role.ADMIN)`. What stays here are the rules that hold even for
an admin, such as not locking yourself out.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from app.domain.entities.audit_entry import AuditEntry
from app.domain.entities.job import Job
from app.domain.entities.lesson import Lesson
from app.domain.entities.user import User
from app.domain.exceptions import ForbiddenError, LessonNotFoundError, UserNotFoundError
from app.domain.repositories.audit_log import AuditLog, AuditPage
from app.domain.repositories.job_repository import JobRepository
from app.domain.repositories.lesson_repository import (
    DEFAULT_LIMIT,
    MAX_LIMIT,
    LessonPage,
    LessonQuery,
    LessonRepository,
)
from app.domain.repositories.user_repository import UserPage, UserRepository
from app.domain.value_objects.audit_action import AuditAction
from app.domain.value_objects.lesson_level import LessonLevel
from app.domain.value_objects.lesson_status import LessonStatus
from app.domain.value_objects.lesson_visibility import LessonVisibility
from app.domain.value_objects.role import Role


def _page_bounds(limit: int, offset: int) -> tuple[int, int]:
    """Same cap as `LessonQuery`, for the listings that have no query object."""
    return max(1, min(limit, MAX_LIMIT)), max(0, offset)


# --- users (7.1) ------------------------------------------------------------


class ListUsers:
    def __init__(self, users: UserRepository) -> None:
        self._users = users

    async def execute(self, limit: int = DEFAULT_LIMIT, offset: int = 0) -> UserPage:
        return await self._users.list_page(*_page_bounds(limit, offset))


@dataclass(frozen=True)
class UpdateUserAccessCommand:
    """`None` means "leave it": neither field can be cleared, only set."""

    actor_id: UUID
    user_id: UUID
    is_active: bool | None = None
    role: Role | None = None
    actor_email: str | None = None


class UpdateUserAccess:
    """Lock or unlock an account, or change its role.

    A change that happened is written to the audit log, with the value each
    field had before. A request that changes nothing writes nothing.
    """

    def __init__(self, users: UserRepository, audit: AuditLog) -> None:
        self._users = users
        self._audit = audit

    async def execute(self, command: UpdateUserAccessCommand) -> User:
        user = await self._users.find_by_id(command.user_id)
        if user is None:
            raise UserNotFoundError("User not found")

        locks = command.is_active is False
        demotes = command.role is not None and command.role is not Role.ADMIN
        if command.user_id == command.actor_id and (locks or demotes):
            # An admin can only lose the role through another admin.
            raise ForbiddenError("An admin cannot lock or demote their own account")

        removes_an_admin = user.is_admin and user.is_active and (locks or demotes)
        # The rule above is not enough when two admins act on each other at the
        # same moment: both were admins when their requests started, so both
        # would pass and the system would be left with none. Taking the lock
        # makes the two changes queue up, and the one that comes second finds
        # its own actor already gone from the list. Whoever gets through is
        # still an active admin, and is not the target, so one always remains.
        if removes_an_admin and command.actor_id not in await self._users.lock_active_admins():
            raise ForbiddenError("This action requires a different role")

        changes: dict[str, object] = {}
        before_and_after: dict[str, dict[str, object]] = {}
        if command.is_active is not None and command.is_active != user.is_active:
            before_and_after["is_active"] = {"from": user.is_active, "to": command.is_active}
            user.set_active(command.is_active)
            changes["is_active"] = user.is_active
        if command.role is not None and command.role is not user.role:
            before_and_after["role"] = {"from": user.role.value, "to": command.role.value}
            user.change_role(command.role)
            changes["role"] = user.role

        if not changes:
            return user
        updated = await self._users.update(user.id, changes)
        await self._audit.record(
            AuditEntry.of(
                AuditAction.USER_ACCESS_CHANGED,
                actor_id=command.actor_id,
                actor_email=command.actor_email,
                target_id=user.id,
                target_label=user.email.value,
                details=before_and_after,
            )
        )
        return updated


# --- lessons (7.2) ----------------------------------------------------------


@dataclass(frozen=True)
class ListAdminLessonsCommand:
    visibility: LessonVisibility | None = None
    search: str | None = None
    status: LessonStatus | None = None
    level: LessonLevel | None = None
    tags: tuple[str, ...] = ()
    limit: int = DEFAULT_LIMIT
    offset: int = 0


class ListLessonsForAdmin:
    """Lessons from every owner. The review queue is `visibility=pending_review`."""

    def __init__(self, lessons: LessonRepository) -> None:
        self._lessons = lessons

    async def execute(self, command: ListAdminLessonsCommand) -> LessonPage:
        return await self._lessons.search(
            LessonQuery(
                visibility=command.visibility,
                search=command.search,
                status=command.status,
                level=command.level,
                tags=command.tags,
                limit=command.limit,
                offset=command.offset,
            )
        )


class ApproveLesson:
    """Move a lesson from `pending_review` to `public`.

    The rule itself is `Lesson.approve()`: a lesson its owner never offered for
    review is refused, so approving cannot publish something private.

    The lesson is loaded with `lock()`, not `find_by_id()`: the check and the
    write have to be one step. Otherwise an owner who takes the lesson back to
    private between the two would see it published anyway.
    """

    def __init__(self, lessons: LessonRepository, audit: AuditLog) -> None:
        self._lessons = lessons
        self._audit = audit

    async def execute(self, lesson_id: UUID, actor: User) -> Lesson:
        lesson = await self._lessons.lock(lesson_id)
        if lesson is None:
            raise LessonNotFoundError("Lesson not found")
        lesson.approve()
        approved = await self._lessons.update(lesson.id, {"visibility": lesson.visibility})
        await self._audit.record(
            AuditEntry.of(
                AuditAction.LESSON_APPROVED,
                actor_id=actor.id,
                actor_email=actor.email.value,
                target_id=lesson.id,
                target_label=lesson.title,
                details={"owner_id": str(lesson.owner_id)},
            )
        )
        return approved


# --- jobs (7.3) -------------------------------------------------------------


@dataclass(frozen=True)
class AdminJob:
    job: Job
    lesson_title: str | None
    owner_email: str | None
    is_stalled: bool


@dataclass(frozen=True)
class AdminJobPage:
    items: list[AdminJob]
    total: int
    limit: int
    offset: int
    unreadable_job_ids: tuple[UUID, ...] = ()


class ListActiveJobs:
    """Jobs that have not finished, each marked stalled or not.

    Stalled means "not finished and unchanged for `stalled_after`", and no
    more than that. A worker writes `updated_at` when a job moves to its next
    step, not while a step is running, so a healthy transcription longer than
    the threshold is flagged too, and so is a job waiting in a long queue. It
    is a reason to look, not proof that a worker died. The Redis heartbeat that
    `docs/erd.md` describes would tell the two apart; nothing writes it yet.
    """

    def __init__(
        self,
        jobs: JobRepository,
        stalled_after: timedelta,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._jobs = jobs
        self._stalled_after = stalled_after
        self._clock = clock

    async def execute(
        self, limit: int = DEFAULT_LIMIT, offset: int = 0, stalled_only: bool = False
    ) -> AdminJobPage:
        limit, offset = _page_bounds(limit, offset)
        cutoff = self._clock() - self._stalled_after

        page = await self._jobs.find_active(
            limit, offset, updated_before=cutoff if stalled_only else None
        )
        return AdminJobPage(
            items=[
                AdminJob(
                    job=overview.job,
                    lesson_title=overview.lesson_title,
                    owner_email=overview.owner_email,
                    is_stalled=overview.job.updated_at < cutoff,
                )
                for overview in page.items
            ],
            total=page.total,
            limit=page.limit,
            offset=page.offset,
            unreadable_job_ids=page.unreadable_job_ids,
        )


# --- audit log (7.4) --------------------------------------------------------


class ListAuditLog:
    """The audit log, newest first. Reading it is not itself audited."""

    def __init__(self, audit: AuditLog) -> None:
        self._audit = audit

    async def execute(
        self,
        limit: int = DEFAULT_LIMIT,
        offset: int = 0,
        action: AuditAction | None = None,
    ) -> AuditPage:
        limit, offset = _page_bounds(limit, offset)
        return await self._audit.list_page(limit, offset, action)
