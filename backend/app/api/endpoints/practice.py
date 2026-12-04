"""Practice API endpoints aligned with the API contract."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.api.dependencies.auth import CurrentUserDep
from app.api.dependencies.practice import get_lesson_facade, get_practice_facade
from app.api.schemas.errors import AUTH_RESPONSES, NOT_FOUND_RESPONSE, VALIDATION_RESPONSE
from app.api.schemas.practice_schemas import (
    HintResponse,
    LessonAttemptItemResponse,
    LessonAttemptRequest,
    LessonAttemptsResponse,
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
from app.api.schemas.validation import MAX_BIGINT, MAX_INT32
from app.application.dto.practice_dto import SessionResultDTO, SubmitAttemptResultDTO
from app.application.facades.lesson_facade import LessonFacade
from app.application.facades.practice_facade import PracticeFacade
from app.domain.services.scoring import ScoringStrategyRegistry

router = APIRouter(
    prefix="/practice",
    tags=["practice"],
    responses={**AUTH_RESPONSES},
)

lessons_router = APIRouter(
    prefix="/lessons",
    tags=["practice"],
    responses={**AUTH_RESPONSES},
)


def _to_word_diff_response(items: list) -> list[WordDiffItemResponse]:
    return [
        WordDiffItemResponse(
            op=d.op.value,
            expected=d.expected,
            actual=d.actual,
            position=d.position,
        )
        for d in items
    ]


def _to_submit_response(dto: SubmitAttemptResultDTO) -> SubmitAttemptResponse:
    return SubmitAttemptResponse(
        attempt_id=dto.attempt_id,
        lesson_id=dto.lesson_id,
        sentence_index=dto.sentence_index,
        score=dto.score,
        score_percent=dto.score_percent,
        strategy=dto.strategy,
        mode=dto.mode,
        status=dto.status.value,
        word_diff=_to_word_diff_response(dto.word_diff),
        error_summary=dto.error_summary,
        details=dto.details,
        cloze_indexes=dto.cloze_indexes,
        hints_used=dto.hints_used,
        created_at=dto.created_at,
    )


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
                sentence_index=s.sentence_index,
                score=s.score,
                status=s.status.value if s.status is not None else None,
                attempts=s.attempts,
                word_diff=_to_word_diff_response(s.word_diff),
            )
            for s in dto.sentences
        ],
        weakest_sentence_index=dto.weakest_sentence_index,
    )


@lessons_router.post(
    "/{lesson_id}/attempts",
    response_model=SubmitAttemptResponse,
    status_code=status.HTTP_201_CREATED,
    responses={**NOT_FOUND_RESPONSE, **VALIDATION_RESPONSE},
)
async def submit_lesson_attempt(
    lesson_id: UUID,
    body: LessonAttemptRequest,
    user: CurrentUserDep,
    facade: PracticeFacade = Depends(get_practice_facade),
) -> SubmitAttemptResponse:
    """Submit a practice attempt for a lesson sentence identified by index."""
    dto = await facade.submit_for_lesson(
        user_id=user.id,
        lesson_id=lesson_id,
        sentence_index=body.sentence_index,
        typed_text=body.typed_text,
        mode=body.mode,
        strategy_name=body.strategy,
        difficulty=body.difficulty,
        session_id=body.session_id,
    )
    return _to_submit_response(dto)


@lessons_router.get(
    "/{lesson_id}/attempts",
    response_model=LessonAttemptsResponse,
    responses={**NOT_FOUND_RESPONSE, **VALIDATION_RESPONSE},
)
async def list_lesson_attempts(
    lesson_id: UUID,
    user: CurrentUserDep,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=MAX_BIGINT),
    facade: PracticeFacade = Depends(get_practice_facade),
) -> LessonAttemptsResponse:
    """Return the caller's paginated attempt history for a lesson."""
    dto = await facade.list_lesson_attempts(
        user_id=user.id,
        lesson_id=lesson_id,
        limit=limit,
        offset=offset,
    )
    return LessonAttemptsResponse(
        lesson_id=dto.lesson_id,
        attempts=[
            LessonAttemptItemResponse(
                attempt_id=a.attempt_id,
                session_id=a.session_id,
                sentence_index=a.sentence_index,
                typed_text=a.typed_text,
                score=a.score,
                score_percent=a.score_percent,
                strategy=a.strategy,
                status=a.status.value,
                word_diff=_to_word_diff_response(a.word_diff),
                cloze_indexes=a.cloze_indexes,
                hints_used=a.hints_used,
                created_at=a.created_at,
            )
            for a in dto.attempts
        ],
        total=dto.total,
        limit=dto.limit,
        offset=dto.offset,
    )


@router.get("/strategies", response_model=StrategiesResponse)
async def list_strategies(user: CurrentUserDep) -> StrategiesResponse:
    """List all registered scoring strategies."""
    _ = user
    return StrategiesResponse(strategies=ScoringStrategyRegistry.available())


@router.post(
    "/sessions",
    response_model=StartSessionResponse,
    status_code=status.HTTP_201_CREATED,
    responses={**NOT_FOUND_RESPONSE, **VALIDATION_RESPONSE},
)
async def start_session(
    body: StartSessionRequest,
    user: CurrentUserDep,
    facade: PracticeFacade = Depends(get_practice_facade),
) -> StartSessionResponse:
    """Start a new dictation practice session for a lesson."""
    dto = await facade.start(
        user_id=user.id,
        lesson_id=body.lesson_id,
        mode=body.mode,
        strategy_name=body.strategy,
        difficulty=body.difficulty,
    )
    return StartSessionResponse(
        session_id=dto.session_id,
        lesson_id=dto.lesson_id,
        mode=dto.mode.value,
        strategy=dto.strategy,
        started_at=dto.started_at,
        sentences=[
            SentencePromptResponse(
                index=s.index,
                start_seconds=s.start_seconds,
                end_seconds=s.end_seconds,
                cloze_indexes=s.cloze_indexes,
            )
            for s in dto.sentences
        ],
    )


@router.post(
    "/sessions/{session_id}/attempts",
    response_model=SubmitAttemptResponse,
    responses={**NOT_FOUND_RESPONSE, **VALIDATION_RESPONSE},
)
async def submit_attempt(
    session_id: UUID,
    body: SubmitAttemptRequest,
    user: CurrentUserDep,
    facade: PracticeFacade = Depends(get_practice_facade),
) -> SubmitAttemptResponse:
    """Submit a typed sentence attempt for scoring and word-level feedback."""
    dto = await facade.submit(
        user_id=user.id,
        session_id=session_id,
        sentence_index=body.sentence_index,
        typed_text=body.typed_text,
    )
    return _to_submit_response(dto)


@router.post(
    "/sessions/{session_id}/skip",
    response_model=SkipSentenceResponse,
    responses={**NOT_FOUND_RESPONSE, **VALIDATION_RESPONSE},
)
async def skip_sentence(
    session_id: UUID,
    body: SkipSentenceRequest,
    user: CurrentUserDep,
    facade: PracticeFacade = Depends(get_practice_facade),
) -> SkipSentenceResponse:
    """Skip a sentence in an active session."""
    dto = await facade.skip(
        user_id=user.id,
        session_id=session_id,
        sentence_index=body.sentence_index,
    )
    return SkipSentenceResponse(
        attempt_id=dto.attempt_id,
        sentence_index=dto.sentence_index,
        score=dto.score,
        status=dto.status.value,
    )


@router.get(
    "/sessions/{session_id}/hint",
    response_model=HintResponse,
    responses={**NOT_FOUND_RESPONSE, **VALIDATION_RESPONSE},
)
async def get_hint(
    session_id: UUID,
    user: CurrentUserDep,
    sentence_index: int = Query(..., ge=0, le=MAX_INT32),
    level: int = Query(..., ge=1, le=3),
    facade: PracticeFacade = Depends(get_practice_facade),
) -> HintResponse:
    """Request a level 1, 2, or 3 hint for a sentence in an active session."""
    dto = await facade.hint(
        user_id=user.id,
        session_id=session_id,
        sentence_index=sentence_index,
        level=level,
    )
    return HintResponse(level=dto.level, text=dto.text, hints_used=dto.hints_used)


@router.post(
    "/sessions/{session_id}/finish",
    response_model=SessionResultResponse,
    responses={**NOT_FOUND_RESPONSE, **VALIDATION_RESPONSE},
)
async def finish_session(
    session_id: UUID,
    user: CurrentUserDep,
    facade: PracticeFacade = Depends(get_practice_facade),
) -> SessionResultResponse:
    """Finalize a practice session and persist its total score."""
    dto = await facade.finish(user_id=user.id, session_id=session_id)
    return _to_session_result_response(dto)


@router.get(
    "/sessions/{session_id}/result",
    response_model=SessionResultResponse,
    responses={**NOT_FOUND_RESPONSE, **VALIDATION_RESPONSE},
)
async def get_session_result(
    session_id: UUID,
    user: CurrentUserDep,
    facade: LessonFacade = Depends(get_lesson_facade),
) -> SessionResultResponse:
    """Fetch current or final results for a practice session."""
    dto = await facade.get_result(user_id=user.id, session_id=session_id)
    return _to_session_result_response(dto)
