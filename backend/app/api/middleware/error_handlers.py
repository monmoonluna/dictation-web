"""One response shape for every error the API returns.

The frontend parses `detail.code` only, so every handler below must produce
`{"detail": {"code": ..., "message": ...}}`.
"""

import logging

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.domain.exceptions import (
    AudioProcessingError,
    AudioProcessorBusyError,
    CaptionUnavailableError,
    DomainError,
    EmailAlreadyExistsError,
    ForbiddenError,
    InactiveUserError,
    IngestionError,
    InvalidCredentialsError,
    InvalidEmailError,
    InvalidJobError,
    InvalidJobTransitionError,
    InvalidLessonError,
    InvalidMediaError,
    InvalidSentenceError,
    InvalidTokenError,
    JobAlreadyRunningError,
    JobNotFoundError,
    LessonNotFoundError,
    MediaDownloadError,
    MediaDurationExceededError,
    MediaNotFoundError,
    MediaNotStoredError,
    MediaTooLargeError,
    MediaUndecodableError,
    MediaUnreadableError,
    QueueUnavailableError,
    UnsupportedMediaFormatError,
    UnsupportedSourceError,
    UserNotFoundError,
)
from app.domain.exceptions.practice_errors import (
    IncompleteFeedbackError,
    InputTooLongError,
    InvalidStatsFilterError,
    LessonEmptyError,
    LessonSessionMismatchError,
    ModeNotSupportedError,
    SentenceNotFoundError,
    SessionAlreadyFinishedError,
    SessionNotFoundError,
    UnknownScoringStrategyError,
)

logger = logging.getLogger(__name__)

STATUS_BY_ERROR: dict[type[DomainError], int] = {
    # Job errors (C, wave 2), per api-contract.md.
    JobAlreadyRunningError: 409,
    JobNotFoundError: 404,
    QueueUnavailableError: 503,
    InvalidEmailError: 422,
    EmailAlreadyExistsError: 409,
    InvalidCredentialsError: 401,
    InvalidTokenError: 401,
    InactiveUserError: 403,
    ForbiddenError: 403,
    UserNotFoundError: 404,
    LessonNotFoundError: 404,
    MediaNotFoundError: 404,
    MediaNotStoredError: 409,
    InvalidLessonError: 400,
    InvalidSentenceError: 400,
    UnknownScoringStrategyError: 400,
    InputTooLongError: 422,
    InvalidStatsFilterError: 422,
    SessionNotFoundError: 404,
    SentenceNotFoundError: 404,
    SessionAlreadyFinishedError: 409,
    LessonEmptyError: 409,
    LessonSessionMismatchError: 400,
    ModeNotSupportedError: 422,
    IncompleteFeedbackError: 500,
    # Merged with the Job entity in PR #15 but never given a status, so both
    # answered 400 by default. An illegal state change is a conflict with the
    # resource as it stands, which is what 409 means.
    InvalidJobError: 400,
    InvalidJobTransitionError: 409,
    IngestionError: 400,
    InvalidMediaError: 400,
    MediaDurationExceededError: 400,
    MediaUndecodableError: 400,
    AudioProcessingError: 502,
    AudioProcessorBusyError: 503,
    MediaTooLargeError: 413,
    UnsupportedMediaFormatError: 415,
    MediaUnreadableError: 500,
    UnsupportedSourceError: 501,
    MediaDownloadError: 502,
    CaptionUnavailableError: 502,
}

CODE_BY_STATUS = {
    400: "BAD_REQUEST",
    401: "UNAUTHORIZED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    429: "TOO_MANY_REQUESTS",
}


def resolve_status_code(exc: DomainError) -> int:
    """Resolve the HTTP status code for a DomainError by walking its MRO."""
    return next(
        (STATUS_BY_ERROR[cls] for cls in type(exc).__mro__ if cls in STATUS_BY_ERROR),
        400,
    )


def _body(code: str, message: str, **extra: object) -> dict[str, object]:
    return {"detail": {"code": code, "message": message, **extra}}


def domain_error_response(exc: DomainError) -> JSONResponse:
    """Build the standard response when a route must return after handling an error."""
    return JSONResponse(
        status_code=resolve_status_code(exc),
        content=_body(exc.code, str(exc)),
    )


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def handle_domain_error(_: Request, exc: DomainError) -> JSONResponse:
        return domain_error_response(exc)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        fields = [
            {
                "field": ".".join(str(part) for part in error["loc"][1:]) or "body",
                "message": error["msg"],
            }
            for error in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content=_body("VALIDATION_ERROR", "The request body is not valid", fields=fields),
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        # Dependencies raise HTTPException with the detail already shaped.
        if isinstance(exc.detail, dict) and "code" in exc.detail:
            # The headers too: without them a 401 loses `WWW-Authenticate` and
            # a 429 loses `Retry-After`.
            return JSONResponse(
                status_code=exc.status_code,
                content={"detail": exc.detail},
                headers=getattr(exc, "headers", None),
            )

        code = CODE_BY_STATUS.get(exc.status_code, "HTTP_ERROR")
        return JSONResponse(
            status_code=exc.status_code,
            content=_body(code, str(exc.detail)),
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        # Log the traceback, never send it to the client.
        logger.exception("unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(
            status_code=500,
            content=_body("INTERNAL_ERROR", "Something went wrong on our side"),
        )


__all__ = ["HTTPException", "register_error_handlers"]
