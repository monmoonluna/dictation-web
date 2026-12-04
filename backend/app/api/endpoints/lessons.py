"""Lesson library endpoints (task 6.1-6.4).

Paths are relative: the /api/v1 prefix is added once in app/main.py, and the
/lessons prefix once on the router below. Writing it again in the decorator
would produce /api/v1/lessons/lessons/...
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status

from app.api.dependencies.auth import CurrentUserDep
from app.api.dependencies.lessons import (
    CreateLessonDep,
    DeleteLessonDep,
    GetLessonDep,
    ListLessonsDep,
    ListPublicLessonsDep,
    SetVisibilityDep,
    UpdateLessonDep,
)
from app.api.schemas.errors import (
    AUTH_RESPONSES,
    INVALID_MEDIA_RESPONSE,
    NOT_FOUND_RESPONSE,
    VALIDATION_RESPONSE,
)
from app.api.schemas.lessons import (
    CreateLessonRequest,
    LessonDetailResponse,
    LessonPageResponse,
    LessonSummaryResponse,
    ListLessonsQuery,
    SentenceResponse,
    SetVisibilityRequest,
    UpdateLessonRequest,
)
from app.application.use_cases.manage_lessons import (
    CreateLessonCommand,
    ListLessonsCommand,
    UpdateLessonCommand,
)
from app.domain.entities.lesson import Lesson
from app.domain.repositories.lesson_repository import LessonPage
from app.domain.value_objects.role import Role

router = APIRouter(
    prefix="/lessons",
    tags=["lessons"],
    responses={**AUTH_RESPONSES},
)


def _summary(lesson: Lesson) -> LessonSummaryResponse:
    return LessonSummaryResponse(
        id=lesson.id,
        owner_id=lesson.owner_id,
        title=lesson.title,
        source_type=lesson.source_type,
        language=lesson.language,
        status=lesson.status,
        visibility=lesson.visibility,
        level=lesson.level,
        tags=lesson.tags,
        duration_seconds=lesson.duration_seconds,
        # A count, not the sentences: a 10-minute lesson has ~150 of them and a
        # page of 20 lessons would carry 3000 rows nobody asked for.
        sentence_count=len(lesson.sentences),
        created_at=lesson.created_at,
        updated_at=lesson.updated_at,
    )


def _detail(lesson: Lesson) -> LessonDetailResponse:
    return LessonDetailResponse(
        **_summary(lesson).model_dump(),
        media_path=lesson.media_path,
        error_message=lesson.error_message,
        sentences=[
            SentenceResponse(
                index=sentence.index,
                text=sentence.text,
                start_seconds=sentence.start_seconds,
                end_seconds=sentence.end_seconds,
            )
            for sentence in lesson.sentences
        ],
    )


def _page(page: LessonPage) -> LessonPageResponse:
    return LessonPageResponse(
        items=[_summary(lesson) for lesson in page.items],
        total=page.total,
        limit=page.limit,
        offset=page.offset,
    )


def _command(query: ListLessonsQuery, user_id: UUID) -> ListLessonsCommand:
    return ListLessonsCommand(
        user_id=user_id,
        search=query.q,
        status=query.status,
        level=query.level,
        tags=query.tag_tuple,
        limit=query.limit,
        offset=query.offset,
    )


@router.get(
    "",
    response_model=LessonPageResponse,
    summary="The caller's own lessons, filtered and paginated",
    responses={**VALIDATION_RESPONSE},
)
async def list_my_lessons(
    current_user: CurrentUserDep,
    use_case: ListLessonsDep,
    query: Annotated[ListLessonsQuery, Query()],
) -> LessonPageResponse:
    return _page(await use_case.execute(_command(query, current_user.id)))


@router.get(
    "/public",
    response_model=LessonPageResponse,
    summary="Approved public lessons from every user",
    responses={**VALIDATION_RESPONSE},
)
async def list_public_lessons(
    current_user: CurrentUserDep,
    use_case: ListPublicLessonsDep,
    query: Annotated[ListLessonsQuery, Query()],
) -> LessonPageResponse:
    """`pending_review` lessons are not listed here: only approved ones."""
    return _page(await use_case.execute(_command(query, current_user.id)))


@router.post(
    "",
    response_model=LessonDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a lesson for the caller",
    responses={**INVALID_MEDIA_RESPONSE, **VALIDATION_RESPONSE},
)
async def create_lesson(
    request: CreateLessonRequest,
    current_user: CurrentUserDep,
    use_case: CreateLessonDep,
) -> LessonDetailResponse:
    """`owner_id` comes from the token, never from the body."""
    lesson = await use_case.execute(
        CreateLessonCommand(
            user_id=current_user.id,
            title=request.title,
            source_type=request.source_type,
            media_path=request.media_path,
            language=request.language,
            level=request.level,
            tags=request.tags,
        )
    )
    return _detail(lesson)


@router.get(
    "/{lesson_id}",
    response_model=LessonDetailResponse,
    summary="One lesson with its sentences",
    responses={**NOT_FOUND_RESPONSE, **VALIDATION_RESPONSE},
)
async def read_lesson(
    lesson_id: UUID,
    current_user: CurrentUserDep,
    use_case: GetLessonDep,
) -> LessonDetailResponse:
    lesson = await use_case.execute(
        lesson_id, current_user.id, is_admin=current_user.role is Role.ADMIN
    )
    return _detail(lesson)


@router.patch(
    "/{lesson_id}",
    response_model=LessonDetailResponse,
    summary="Rename, re-level or re-tag a lesson the caller owns",
    responses={**NOT_FOUND_RESPONSE, **VALIDATION_RESPONSE},
)
async def update_lesson(
    lesson_id: UUID,
    request: UpdateLessonRequest,
    current_user: CurrentUserDep,
    use_case: UpdateLessonDep,
) -> LessonDetailResponse:
    sent = request.model_fields_set
    lesson = await use_case.execute(
        UpdateLessonCommand(
            lesson_id=lesson_id,
            user_id=current_user.id,
            title=request.title,
            level=request.level,
            tags=request.tags,
            # `model_fields_set` separates "sent as null" (clear it) from
            # "not sent at all" (leave it), which None alone cannot express.
            level_sent="level" in sent,
            tags_sent="tags" in sent,
        )
    )
    return _detail(lesson)


@router.put(
    "/{lesson_id}/visibility",
    response_model=LessonDetailResponse,
    summary="Share a lesson or make it private again",
    responses={**NOT_FOUND_RESPONSE, **VALIDATION_RESPONSE},
)
async def set_lesson_visibility(
    lesson_id: UUID,
    request: SetVisibilityRequest,
    current_user: CurrentUserDep,
    use_case: SetVisibilityDep,
) -> LessonDetailResponse:
    """A normal user can reach `pending_review`; only an admin sets `public`."""
    lesson = await use_case.execute(
        lesson_id,
        current_user.id,
        request.visibility,
        is_admin=current_user.role is Role.ADMIN,
    )
    return _detail(lesson)


@router.delete(
    "/{lesson_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a lesson the caller owns",
    responses={**NOT_FOUND_RESPONSE, **VALIDATION_RESPONSE},
)
async def delete_lesson(
    lesson_id: UUID,
    current_user: CurrentUserDep,
    use_case: DeleteLessonDep,
) -> None:
    """Sentences go with it: the foreign key is ON DELETE CASCADE."""
    await use_case.execute(
        lesson_id,
        current_user.id,
        current_user.email.value,
        is_admin=current_user.role is Role.ADMIN,
    )
