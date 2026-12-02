"""Unit tests for FinishSession use case."""

from uuid import uuid4

import pytest

from app.application.use_cases.practice.finish_session import FinishSession
from app.application.use_cases.practice.skip_sentence import SkipSentence
from app.application.use_cases.practice.start_session import StartSession
from app.application.use_cases.practice.submit_attempt import SubmitAttempt
from app.domain.exceptions.errors import LessonNotFoundError
from app.domain.exceptions.practice_errors import SessionAlreadyFinishedError
from app.domain.value_objects.reference_sentence import ReferenceSentence
from tests.fakes.in_memory_practice import (
    InMemoryAttemptRepository,
    InMemoryPracticeSessionRepository,
    InMemorySentenceReader,
)


async def test_finish_session_uses_latest_attempt_and_all_lesson_sentences() -> None:
    user_id = uuid4()
    lesson_id = uuid4()
    session_repo = InMemoryPracticeSessionRepository()
    attempt_repo = InMemoryAttemptRepository()
    reader = InMemorySentenceReader(
        [
            ReferenceSentence(
                lesson_id=lesson_id, index=0, text="one two", start_seconds=0.0, end_seconds=1.0
            ),
            ReferenceSentence(
                lesson_id=lesson_id, index=1, text="three four", start_seconds=1.0, end_seconds=2.0
            ),
            ReferenceSentence(
                lesson_id=lesson_id, index=2, text="five six", start_seconds=2.0, end_seconds=3.0
            ),
        ]
    )

    started = await StartSession(session_repo, reader).execute(user_id, lesson_id)
    submit = SubmitAttempt(session_repo, attempt_repo, reader)
    # idx 0: first 0.0 then 1.0 -> latest 1.0; idx 1: skipped 0.0; idx 2: unattempted 0.0 => 1/3
    await submit.execute(user_id, 0, "wrong", session_id=started.session_id)
    await submit.execute(user_id, 0, "one two", session_id=started.session_id)
    await SkipSentence(session_repo, attempt_repo, reader).execute(user_id, started.session_id, 1)

    finish = FinishSession(session_repo, attempt_repo, reader)
    result = await finish.execute(user_id, started.session_id)

    assert result.total_score == pytest.approx(1 / 3)
    assert result.total_score_percent == 33
    assert result.finished_at is not None
    assert len(result.sentences) == 3
    assert result.sentences[0].attempts == 2

    with pytest.raises(SessionAlreadyFinishedError):
        await finish.execute(user_id, started.session_id)


async def test_finish_session_raises_lesson_not_found_when_lesson_deleted() -> None:
    user_id = uuid4()
    lesson_id = uuid4()
    session_repo = InMemoryPracticeSessionRepository()
    attempt_repo = InMemoryAttemptRepository()
    reader = InMemorySentenceReader(
        [
            ReferenceSentence(
                lesson_id=lesson_id, index=0, text="one", start_seconds=0.0, end_seconds=1.0
            ),
            ReferenceSentence(
                lesson_id=lesson_id, index=1, text="two", start_seconds=1.0, end_seconds=2.0
            ),
        ]
    )

    started = await StartSession(session_repo, reader).execute(user_id, lesson_id)
    await SubmitAttempt(session_repo, attempt_repo, reader).execute(
        user_id, 0, "one", session_id=started.session_id
    )
    await session_repo.update(started.session_id, {"lesson_id": None})

    with pytest.raises(LessonNotFoundError):
        await FinishSession(session_repo, attempt_repo, reader).execute(user_id, started.session_id)

    saved = await session_repo.find_by_id(started.session_id)
    assert saved is not None
    assert saved.finished_at is None
    assert saved.total_score is None
