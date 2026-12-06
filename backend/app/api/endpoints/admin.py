"""Admin endpoints (task 7.1-7.4, `docs/api-contract.md` section 4.4).

The role check sits on the router, not on each route, so a route added here
later cannot forget it. It reads the role from the database on every request:
a demoted admin loses these routes at once, not when their token expires.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.api.dependencies.admin import (
    ApproveLessonDep,
    ListActiveJobsDep,
    ListAuditLogDep,
    ListLessonsForAdminDep,
    ListUsersDep,
    UpdateUserAccessDep,
)
from app.api.dependencies.auth import AdminDep, require_role
from app.api.endpoints.jobs import _response as job_response
from app.api.endpoints.lessons import _detail as lesson_detail
from app.api.endpoints.lessons import _page as lesson_page
from app.api.endpoints.users import _to_response as user_response
from app.api.schemas.admin import (
    AdminJobPageResponse,
    AdminJobResponse,
    AdminJobsQuery,
    AdminLessonsQuery,
    AdminPageQuery,
    AuditEntryResponse,
    AuditLogQuery,
    AuditPageResponse,
    UpdateUserRequest,
    UserPageResponse,
)
from app.api.schemas.auth import UserResponse
from app.api.schemas.errors import (
    AUTH_RESPONSES,
    NOT_FOUND_RESPONSE,
    VALIDATION_RESPONSE,
    ErrorResponse,
)
from app.api.schemas.lessons import LessonDetailResponse, LessonPageResponse
from app.application.use_cases.manage_admin import (
    ListAdminLessonsCommand,
    UpdateUserAccessCommand,
)
from app.domain.value_objects.role import Role

router = APIRouter(
    prefix="/admin",
    tags=["admin"],
    dependencies=[Depends(require_role(Role.ADMIN))],
    responses={
        **AUTH_RESPONSES,
        403: {
            "model": ErrorResponse,
            "description": "The caller is not an admin (code FORBIDDEN)",
        },
    },
)


@router.get(
    "/users",
    response_model=UserPageResponse,
    summary="Every account, oldest first",
    responses={**VALIDATION_RESPONSE},
)
async def list_users(
    use_case: ListUsersDep,
    query: Annotated[AdminPageQuery, Query()],
) -> UserPageResponse:
    page = await use_case.execute(limit=query.limit, offset=query.offset)
    return UserPageResponse(
        items=[user_response(user) for user in page.items],
        total=page.total,
        limit=page.limit,
        offset=page.offset,
    )


@router.patch(
    "/users/{user_id}",
    response_model=UserResponse,
    summary="Lock or unlock an account, or change its role",
    responses={**NOT_FOUND_RESPONSE, **VALIDATION_RESPONSE},
)
async def update_user(
    user_id: UUID,
    request: UpdateUserRequest,
    current_admin: AdminDep,
    use_case: UpdateUserAccessDep,
) -> UserResponse:
    """A locked account is refused on its next request; no token has to expire.

    An admin cannot lock or demote their own account (403 `FORBIDDEN`): that
    has to come from another admin, so one always remains.
    """
    user = await use_case.execute(
        UpdateUserAccessCommand(
            actor_id=current_admin.id,
            actor_email=current_admin.email.value,
            user_id=user_id,
            is_active=request.is_active,
            role=request.role,
        )
    )
    return user_response(user)


@router.get(
    "/lessons",
    response_model=LessonPageResponse,
    summary="Lessons from every owner; the review queue with visibility=pending_review",
    responses={**VALIDATION_RESPONSE},
)
async def list_lessons(
    use_case: ListLessonsForAdminDep,
    query: Annotated[AdminLessonsQuery, Query()],
) -> LessonPageResponse:
    page = await use_case.execute(
        ListAdminLessonsCommand(
            visibility=query.visibility,
            search=query.q,
            status=query.status,
            level=query.level,
            tags=query.tag_tuple,
            limit=query.limit,
            offset=query.offset,
        )
    )
    return lesson_page(page)


@router.post(
    "/lessons/{lesson_id}/approve",
    response_model=LessonDetailResponse,
    summary="Approve a lesson waiting for review, making it public",
    responses={
        **NOT_FOUND_RESPONSE,
        **VALIDATION_RESPONSE,
        400: {
            "model": ErrorResponse,
            "description": "The lesson is not waiting for review (code INVALID_LESSON)",
        },
    },
)
async def approve_lesson(
    lesson_id: UUID, current_admin: AdminDep, use_case: ApproveLessonDep
) -> LessonDetailResponse:
    """Only a `pending_review` lesson can be approved, so a second approval,
    or one for a lesson its owner kept private, answers 400 and changes nothing."""
    return lesson_detail(await use_case.execute(lesson_id, current_admin))


@router.get(
    "/jobs",
    response_model=AdminJobPageResponse,
    summary="Jobs that have not finished, the least recently updated first",
    responses={**VALIDATION_RESPONSE},
)
async def list_jobs(
    use_case: ListActiveJobsDep,
    query: Annotated[AdminJobsQuery, Query()],
) -> AdminJobPageResponse:
    """`is_stalled` marks a job that has not changed for
    `JOB_STALLED_AFTER_SECONDS`. `stalled=true` keeps only those, and `total`
    then counts only those.

    It means "quiet for that long", not "the worker died": a job's row changes
    when it moves to the next step, so one long step, or a long wait in the
    queue, is flagged as well.

    A job whose stored row is corrupt is listed by id in `unreadable_job_ids`
    rather than failing the request."""
    page = await use_case.execute(
        limit=query.limit, offset=query.offset, stalled_only=query.stalled
    )
    return AdminJobPageResponse(
        items=[
            AdminJobResponse(
                **job_response(item.job).model_dump(),
                lesson_title=item.lesson_title,
                owner_email=item.owner_email,
                is_stalled=item.is_stalled,
            )
            for item in page.items
        ],
        total=page.total,
        limit=page.limit,
        offset=page.offset,
        unreadable_job_ids=list(page.unreadable_job_ids),
    )


@router.get(
    "/audit-logs",
    response_model=AuditPageResponse,
    summary="What was done, by whom and to what, the newest first",
    responses={**VALIDATION_RESPONSE},
)
async def list_audit_log(
    use_case: ListAuditLogDep,
    query: Annotated[AuditLogQuery, Query()],
) -> AuditPageResponse:
    """Written when an admin locks, unlocks or changes the role of an account,
    when a lesson is approved, and when anyone changes their password.

    An entry is saved in the same transaction as the change, so there is none
    for a request that failed, and none for one that changed nothing. Entries
    cannot be edited or deleted through the API."""
    page = await use_case.execute(limit=query.limit, offset=query.offset, action=query.action)
    return AuditPageResponse(
        items=[
            AuditEntryResponse(
                id=entry.id,
                occurred_at=entry.occurred_at,
                action=entry.action,
                actor_id=entry.actor_id,
                actor_email=entry.actor_email,
                target_type=entry.target_type,
                target_id=entry.target_id,
                target_label=entry.target_label,
                details=entry.details,
                request_id=entry.request_id,
            )
            for entry in page.items
        ],
        total=page.total,
        limit=page.limit,
        offset=page.offset,
    )
