"""Practice API endpoints with domain error mapping via custom APIRoute."""

from collections.abc import Callable, Coroutine
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from app.api.dependencies.current_user import get_current_user_id
from app.api.dependencies.practice import get_lesson_facade, get_practice_facade
from app.api.schemas.practice_schemas import (
    HintResponse,
    SentencePromptResponse,
    SentenceResultResponse,
    SessionResultResponse,
    SkipSentenceRequest,
    SkipSentenceResponse,
    StartSessionRequest,
    StartSessionResponse,
    StrategiesResponse,
    SubmitAttemptRequest,
    SubmitAttemptResponse,
    WordDiffItemResponse,
)
from app.application.dto.practice_dto import SessionResultDTO
from app.application.facades.lesson_facade import LessonFacade
from app.application.facades.practice_facade import PracticeFacade
from app.domain.exceptions.practice_errors import PracticeError
from app.domain.services.scoring import ScoringStrategyRegistry

_ERROR_STATUS_MAP: dict[str, int] = {
    "UNKNOWN_STRATEGY": status.HTTP_400_BAD_REQUEST,
    "UNAUTHORIZED": status.HTTP_401_UNAUTHORIZED,
    "SESSION_NOT_FOUND": status.HTTP_404_NOT_FOUND,
    "SENTENCE_NOT_FOUND": status.HTTP_404_NOT_FOUND,
    "SESSION_FINISHED": status.HTTP_409_CONFLICT,
    "LESSON_EMPTY": status.HTTP_409_CONFLICT,
    "MODE_NOT_SUPPORTED": status.HTTP_422_UNPROCESSABLE_ENTITY,
    "INVALID_STATS_FILTER": status.HTTP_422_UNPROCESSABLE_ENTITY,
    "INCOMPLETE_FEEDBACK": status.HTTP_500_INTERNAL_SERVER_ERROR,
}


class PracticeErrorRoute(APIRoute):
    """APIRoute that translates domain PracticeError into structured JSON responses."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        original_handler = super().get_route_handler()

        async def custom_handler(request: Request) -> Response:
            try:
                return await original_handler(request)
            except PracticeError as exc:
                http_status = _ERROR_STATUS_MAP.get(exc.code, status.HTTP_400_BAD_REQUEST)
                return JSONResponse(
                    status_code=http_status,
                    content={"detail": str(exc), "code": exc.code},
                )

        return custom_handler


router = APIRouter(prefix="/practice", tags=["practice"], route_class=PracticeErrorRoute)


def _to_session_result_response(dto: SessionResultDTO) -> SessionResultResponse:
    return SessionResultResponse(
        session_id=dto.session_id,
        lesson_id=dto.lesson_id,
        strategy=dto.strategy,
        total_score=dto.total_score,
        total_score_percent=dto.total_score_percent,
        finished_at=dto.finished_at,
        sentences=[
            SentenceResultResponse(
                sentence_id=s.sentence_id,
                score=s.score,
                status=s.status.value if s.status is not None else None,
                attempts=s.attempts,
                word_diff=[
                    WordDiffItemResponse(
                        op=d.op.value,
                        expected=d.expected,
                        actual=d.actual,
                        position=d.position,
                    )
                    for d in s.word_diff
                ],
            )
            for s in dto.sentences
        ],
        weakest_sentence_id=dto.weakest_sentence_id,
    )


@router.get("/strategies", response_model=StrategiesResponse)
async def list_strategies(
    _user_id: UUID = Depends(get_current_user_id),
) -> StrategiesResponse:
    """List all registered scoring strategies."""
    return StrategiesResponse(strategies=ScoringStrategyRegistry.available())


@router.post(
    "/sessions",
    response_model=StartSessionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def start_session(
    payload: StartSessionRequest,
    user_id: UUID = Depends(get_current_user_id),
    facade: PracticeFacade = Depends(get_practice_facade),
) -> StartSessionResponse:
    """Start a new dictation practice session."""
    dto = await facade.start(
        user_id=user_id,
        lesson_id=payload.lesson_id,
        mode=payload.mode,
        strategy_name=payload.strategy,
        difficulty=payload.difficulty,
    )
    return StartSessionResponse(
        session_id=dto.session_id,
        lesson_id=dto.lesson_id,
        mode=dto.mode.value,
        strategy=dto.strategy,
        started_at=dto.started_at,
        sentences=[
            SentencePromptResponse(
                id=s.id,
                start_seconds=s.start_seconds,
                end_seconds=s.end_seconds,
            )
            for s in dto.sentences
        ],
    )


@router.post("/sessions/{session_id}/attempts", response_model=SubmitAttemptResponse)
async def submit_attempt(
    session_id: UUID,
    payload: SubmitAttemptRequest,
    user_id: UUID = Depends(get_current_user_id),
    facade: PracticeFacade = Depends(get_practice_facade),
) -> SubmitAttemptResponse:
    """Submit a typed sentence attempt and receive scored word-level feedback."""
    dto = await facade.submit(
        user_id=user_id,
        session_id=session_id,
        sentence_id=payload.sentence_id,
        typed_text=payload.typed_text,
    )
    return SubmitAttemptResponse(
        attempt_id=dto.attempt_id,
        sentence_id=dto.sentence_id,
        score=dto.score,
        score_percent=dto.score_percent,
        strategy=dto.strategy,
        status=dto.status.value,
        word_diff=[
            WordDiffItemResponse(
                op=d.op.value,
                expected=d.expected,
                actual=d.actual,
                position=d.position,
            )
            for d in dto.word_diff
        ],
        error_summary=dto.error_summary,
        details=dto.details,
        hints_used=dto.hints_used,
    )


@router.post("/sessions/{session_id}/skip", response_model=SkipSentenceResponse)
async def skip_sentence(
    session_id: UUID,
    payload: SkipSentenceRequest,
    user_id: UUID = Depends(get_current_user_id),
    facade: PracticeFacade = Depends(get_practice_facade),
) -> SkipSentenceResponse:
    """Skip a sentence in the session with score 0."""
    dto = await facade.skip(
        user_id=user_id,
        session_id=session_id,
        sentence_id=payload.sentence_id,
    )
    return SkipSentenceResponse(
        attempt_id=dto.attempt_id,
        sentence_id=dto.sentence_id,
        score=dto.score,
        status=dto.status.value,
    )


@router.get("/sessions/{session_id}/hint", response_model=HintResponse)
async def get_hint(
    session_id: UUID,
    sentence_id: UUID = Query(...),
    level: int = Query(..., ge=1, le=3),
    user_id: UUID = Depends(get_current_user_id),
    facade: PracticeFacade = Depends(get_practice_facade),
) -> HintResponse:
    """Get a progressive hint (level 1-3) for a sentence."""
    dto = await facade.hint(
        user_id=user_id,
        session_id=session_id,
        sentence_id=sentence_id,
        level=level,
    )
    return HintResponse(level=dto.level, text=dto.text, hints_used=dto.hints_used)


@router.post("/sessions/{session_id}/finish", response_model=SessionResultResponse)
async def finish_session(
    session_id: UUID,
    user_id: UUID = Depends(get_current_user_id),
    facade: PracticeFacade = Depends(get_practice_facade),
) -> SessionResultResponse:
    """Finish a practice session and compute total lesson score."""
    dto = await facade.finish(user_id=user_id, session_id=session_id)
    return _to_session_result_response(dto)


@router.get("/sessions/{session_id}/result", response_model=SessionResultResponse)
async def get_session_result(
    session_id: UUID,
    user_id: UUID = Depends(get_current_user_id),
    facade: LessonFacade = Depends(get_lesson_facade),
) -> SessionResultResponse:
    """Get detailed practice results for a session."""
    dto = await facade.get_result(user_id=user_id, session_id=session_id)
    return _to_session_result_response(dto)
