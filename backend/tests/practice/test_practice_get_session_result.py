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
    s1, s2 = uuid4(), uuid4()
    session_repo = InMemoryPracticeSessionRepository()
    attempt_repo = InMemoryAttemptRepository()
    reader = InMemorySentenceReader(
        [
            ReferenceSentence(
                id=s1, lesson_id=lesson_id, text="hello", start_seconds=0.0, end_seconds=1.0
            ),
            ReferenceSentence(
                id=s2, lesson_id=lesson_id, text="world", start_seconds=1.0, end_seconds=2.0
            ),
        ]
    )

    started = await StartSession(session_repo, reader).execute(user_id, lesson_id)
    await SubmitAttempt(session_repo, attempt_repo, reader).execute(
        user_id, started.session_id, s1, "hello"
    )

    result = await GetSessionResult(session_repo, attempt_repo, reader).execute(
        user_id, started.session_id
    )
    assert result.finished_at is None
    assert result.total_score == 0.5
    assert result.weakest_sentence_id == s2
