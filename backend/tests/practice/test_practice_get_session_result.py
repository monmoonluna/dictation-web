"""Unit tests for GetSessionResult use case."""

from uuid import uuid4

from app.application.use_cases.practice.get_session_result import GetSessionResult
from app.application.use_cases.practice.start_session import StartSession
from app.application.use_cases.practice.submit_attempt import SubmitAttempt
from app.domain.value_objects.reference_sentence import ReferenceSentence
from tests.fakes.in_memory_practice import (
    InMemoryAttemptRepository,
    InMemoryPracticeSessionRepository,
    InMemorySentenceReader,
)


async def test_get_session_result_works_before_finish() -> None:
    user_id = uuid4()
    lesson_id = uuid4()
    session_repo = InMemoryPracticeSessionRepository()
    attempt_repo = InMemoryAttemptRepository()
    reader = InMemorySentenceReader(
        [
            ReferenceSentence(
                lesson_id=lesson_id, index=0, text="hello", start_seconds=0.0, end_seconds=1.0
            ),
            ReferenceSentence(
                lesson_id=lesson_id, index=1, text="world", start_seconds=1.0, end_seconds=2.0
            ),
        ]
    )

    started = await StartSession(session_repo, reader).execute(user_id, lesson_id)
    await SubmitAttempt(session_repo, attempt_repo, reader).execute(
        user_id, 0, "hello", session_id=started.session_id
    )

    result = await GetSessionResult(session_repo, attempt_repo, reader).execute(
        user_id, started.session_id
    )
    assert result.finished_at is None
    assert result.total_score == 0.5
    assert result.weakest_sentence_index == 1


async def test_get_session_result_weakest_is_none_when_all_perfect() -> None:
    user_id = uuid4()
    lesson_id = uuid4()
    session_repo = InMemoryPracticeSessionRepository()
    attempt_repo = InMemoryAttemptRepository()
    reader = InMemorySentenceReader(
        [
            ReferenceSentence(
                lesson_id=lesson_id, index=0, text="hello", start_seconds=0.0, end_seconds=1.0
            ),
        ]
    )

    started = await StartSession(session_repo, reader).execute(user_id, lesson_id)
    await SubmitAttempt(session_repo, attempt_repo, reader).execute(
        user_id, 0, "hello", session_id=started.session_id
    )

    result = await GetSessionResult(session_repo, attempt_repo, reader).execute(
        user_id, started.session_id
    )
    assert result.total_score == 1.0
    assert result.weakest_sentence_index is None


async def test_get_session_result_preserves_scores_when_lesson_deleted() -> None:
    user_id = uuid4()
    lesson_id = uuid4()
    session_repo = InMemoryPracticeSessionRepository()
    attempt_repo = InMemoryAttemptRepository()
    reader = InMemorySentenceReader(
        [
            ReferenceSentence(
                lesson_id=lesson_id, index=0, text="hello", start_seconds=0.0, end_seconds=1.0
            ),
        ]
    )

    started = await StartSession(session_repo, reader).execute(user_id, lesson_id)
    await SubmitAttempt(session_repo, attempt_repo, reader).execute(
        user_id, 0, "hello", session_id=started.session_id
    )
    await session_repo.update(started.session_id, {"lesson_id": None})

    result = await GetSessionResult(session_repo, attempt_repo, reader).execute(
        user_id, started.session_id
    )
    assert result.lesson_id is None
    assert result.total_score == 1.0
    assert len(result.sentences) == 1
    assert result.sentences[0].sentence_index == 0
