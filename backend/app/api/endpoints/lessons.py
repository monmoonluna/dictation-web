"""Lesson library endpoints (task 6.1-6.4).

Paths are relative: the /api/v1 prefix is added once in app/main.py, and the
/lessons prefix once on the router below. Writing it again in the decorator
would produce /api/v1/lessons/lessons/...
"""

from collections.abc import AsyncIterator, Callable, Coroutine
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, File, Form, Query, Request, Response, UploadFile, status
from fastapi.responses import StreamingResponse
from fastapi.routing import APIRoute
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import Message

from app.api.dependencies.auth import CurrentUserDep
from app.api.dependencies.lessons import (
    CreateLessonDep,
    DeleteLessonDep,
    GetLessonDep,
    ListLessonsDep,
    ListPublicLessonsDep,
    ReadLessonMediaDep,
    SetVisibilityDep,
    UpdateLessonDep,
    UploadLessonDep,
)
from app.api.prefix import API_PREFIX
from app.api.schemas.errors import (
    AUTH_RESPONSES,
    INVALID_LESSON_RESPONSE,
    MEDIA_NOT_STORED_RESPONSE,
    NOT_FOUND_RESPONSE,
    UPLOAD_ERROR_RESPONSES,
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
    TitleText,
    UpdateLessonRequest,
)
from app.api.schemas.validation import LanguageText, TagText
from app.application.use_cases.manage_lessons import (
    CreateLessonCommand,
    ListLessonsCommand,
    UpdateLessonCommand,
)
from app.application.use_cases.upload_lesson import UploadLessonCommand
from app.container import get_settings
from app.domain.entities.lesson import MAX_TAGS, Lesson
from app.domain.exceptions import MediaTooLargeError
from app.domain.repositories.lesson_repository import LessonPage
from app.domain.value_objects.lesson_level import LessonLevel
from app.domain.value_objects.lesson_status import LessonStatus
from app.domain.value_objects.role import Role
from app.domain.value_objects.source_type import SourceType

UPLOAD_CHUNK_SIZE: int = 64 * 1024
# Allowance for multipart boundaries, part headers, title/language/level/tags metadata.
UPLOAD_MULTIPART_OVERHEAD_BYTES: int = 64 * 1024


class _UploadContentLengthRoute(APIRoute):
    """Reject oversized upload requests before Starlette finishes spooling multipart data.

    FastAPI parses `await request.form()` before resolving `Depends(...)`, so a
    dependency-based size check would run only after Starlette has spooled the
    entire request body to temp storage. Wrapping the route handler runs inside
    FastAPI's exception middleware (so `MediaTooLargeError` renders our 413
    error envelope) yet strictly before `request.form()`. Checking both the
    `Content-Length` header and every incoming ASGI `http.request` chunk blocks
    declared oversized uploads, chunked uploads without `Content-Length`, and
    forged small `Content-Length` headers alike.
    """

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        original_handler = super().get_route_handler()
        if getattr(self.endpoint, "__name__", None) != "upload_lesson":
            return original_handler

        async def guarded_handler(request: Request) -> Response:
            settings_provider = request.app.dependency_overrides.get(get_settings, get_settings)
            settings = settings_provider()
            max_file_bytes = settings.max_upload_size_mb * 1024 * 1024
            max_request_bytes = max_file_bytes + UPLOAD_MULTIPART_OVERHEAD_BYTES

            raw_length = request.headers.get("content-length")
            if raw_length is not None:
                try:
                    content_length = int(raw_length)
                except ValueError:
                    content_length = None
                if content_length is not None and content_length > max_request_bytes:
                    raise MediaTooLargeError(
                        f"Media file size exceeds limit ({max_file_bytes} bytes)"
                    )

            original_receive = request.receive
            received_bytes = 0
            exceeded_error: MediaTooLargeError | None = None

            async def bounded_receive() -> Message:
                nonlocal received_bytes, exceeded_error
                message = await original_receive()
                if message.get("type") == "http.request":
                    received_bytes += len(message.get("body", b""))
                    if received_bytes > max_request_bytes:
                        exceeded_error = MediaTooLargeError(
                            f"Media file size exceeds limit ({max_file_bytes} bytes)"
                        )
                        raise exceeded_error
                return message

            bounded_request = Request(
                request.scope,
                receive=bounded_receive,
                send=request._send,
            )
            try:
                return await original_handler(bounded_request)
            except StarletteHTTPException:
                # FastAPI's `get_request_handler` converts non-HTTPException
                # errors raised inside `request.form()` into a generic 400.
                # Re-raise our original `MediaTooLargeError` so the domain
                # error handler produces `413 MEDIA_TOO_LARGE`.
                if exceeded_error is not None:
                    raise exceeded_error from None
                raise

        return guarded_handler


router = APIRouter(
    prefix="/lessons",
    tags=["lessons"],
    route_class=_UploadContentLengthRoute,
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


def _audio_url(lesson: Lesson) -> str | None:
    """The media route for a lesson that should have stored bytes, else None.

    Built from the lesson id rather than from `media_path`, so the stored path
    never reaches a client.

    An upload always has its file. A lesson fetched from a URL has a playback
    copy only once the worker has processed it, and asking the disk here would
    put file I/O in a response builder that runs for every lesson in a list, so
    `ready` stands in for it: a `draft`, `processing` or `failed` remote lesson
    advertises nothing. The remaining mismatch -- `ready` but no copy, which is
    every remote lesson processed before the worker started keeping one -- is
    what the route's 409 is for, and the client falls back to its own engine.
    """
    if lesson.source_type is SourceType.LOCAL_FILE or lesson.status is LessonStatus.READY:
        return f"{API_PREFIX}/lessons/{lesson.id}/media"
    return None


def _detail(lesson: Lesson) -> LessonDetailResponse:
    return LessonDetailResponse(
        **_summary(lesson).model_dump(),
        media_path=lesson.media_path,
        audio_url=_audio_url(lesson),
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
    responses={**INVALID_LESSON_RESPONSE, **VALIDATION_RESPONSE},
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


async def _iter_upload_chunks(file: UploadFile) -> AsyncIterator[bytes]:
    while chunk := await file.read(UPLOAD_CHUNK_SIZE):
        yield chunk


@router.post(
    "/upload",
    response_model=LessonDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a local media file and register a draft lesson",
    responses={**UPLOAD_ERROR_RESPONSES, **VALIDATION_RESPONSE},
)
async def upload_lesson(
    current_user: CurrentUserDep,
    use_case: UploadLessonDep,
    file: Annotated[UploadFile, File()],
    title: Annotated[TitleText, Form()],
    tags: Annotated[list[TagText], Form(default_factory=list, max_length=MAX_TAGS)],
    language: Annotated[LanguageText, Form()] = "en",
    level: Annotated[LessonLevel | None, Form()] = None,
) -> LessonDetailResponse:
    """Validate and store a local upload under a server-issued path, then create the lesson."""
    try:
        lesson = await use_case.execute(
            UploadLessonCommand(
                user_id=current_user.id,
                title=title,
                filename=file.filename or "",
                chunks=_iter_upload_chunks(file),
                language=language,
                level=level,
                tags=tags,
            )
        )
    finally:
        await file.close()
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


@router.get(
    "/{lesson_id}/media",
    summary="The lesson's stored audio",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": "The stored audio bytes.",
            "content": {
                "audio/mpeg": {"schema": {"type": "string", "format": "binary"}},
                "audio/wav": {"schema": {"type": "string", "format": "binary"}},
                "audio/mp4": {"schema": {"type": "string", "format": "binary"}},
                "video/mp4": {"schema": {"type": "string", "format": "binary"}},
            },
        },
        **NOT_FOUND_RESPONSE,
        **MEDIA_NOT_STORED_RESPONSE,
        **VALIDATION_RESPONSE,
    },
)
async def read_lesson_media(
    lesson_id: UUID,
    current_user: CurrentUserDep,
    use_case: ReadLessonMediaDep,
) -> StreamingResponse:
    """Stream the audio the player needs, for any lesson this caller may read.

    Same visibility rule as `GET /lessons/{id}`, so a public lesson plays for
    everyone and a private one is 404 for everyone else -- the bytes must not be
    reachable by a rule looser than the metadata they belong to.

    No `Range` support, and `Accept-Ranges: none` says so: the frontend fetches
    the whole file once into a blob and seeks inside that, so byte ranges would
    be code with no caller. A browser asked to stream this URL directly cannot
    anyway, since it carries no bearer token.
    """
    stored, content_type = await use_case.execute(
        lesson_id, current_user.id, is_admin=current_user.role is Role.ADMIN
    )
    return StreamingResponse(
        stored.chunks,
        media_type=content_type,
        headers={
            # The length is from the same stat as the bytes, so a client can
            # show real progress instead of an indeterminate spinner.
            "Content-Length": str(stored.size_bytes),
            "Accept-Ranges": "none",
            # Private audio must not be cached by a shared proxy, but a reload
            # during practice should not re-download a 50 MB file either.
            "Cache-Control": "private, max-age=3600",
        },
    )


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
