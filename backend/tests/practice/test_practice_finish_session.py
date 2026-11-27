"""Unit tests for FinishSession use case."""

from uuid import uuid4

import pytest

from app.application.use_cases.practice.finish_session import FinishSession
from app.application.use_cases.practice.skip_sentence import SkipSentence
from app.application.use_cases.practice.start_session import StartSession
from app.application.use_cases.practice.submit_attempt import SubmitAttempt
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
    s1, s2, s3 = uuid4(), uuid4(), uuid4()
    session_repo = InMemoryPracticeSessionRepository()
    attempt_repo = InMemoryAttemptRepository()
    reader = InMemorySentenceReader(
        [
            ReferenceSentence(
                id=s1, lesson_id=lesson_id, text="one two", start_seconds=0.0, end_seconds=1.0
            ),
            ReferenceSentence(
                id=s2, lesson_id=lesson_id, text="three four", start_seconds=1.0, end_seconds=2.0
            ),
            ReferenceSentence(
                id=s3, lesson_id=lesson_id, text="five six", start_seconds=2.0, end_seconds=3.0
            ),
        ]
    )

    started = await StartSession(session_repo, reader).execute(user_id, lesson_id)
    submit = SubmitAttempt(session_repo, attempt_repo, reader)
    # s1: first 0.0 then 1.0 -> latest 1.0; s2: skipped 0.0; s3: unattempted 0.0 => total 1/3
    await submit.execute(user_id, started.session_id, s1, "wrong")
    await submit.execute(user_id, started.session_id, s1, "one two")
    await SkipSentence(session_repo, attempt_repo, reader).execute(user_id, started.session_id, s2)

    finish = FinishSession(session_repo, attempt_repo, reader)
    result = await finish.execute(user_id, started.session_id)

    assert result.total_score == pytest.approx(1 / 3)
    assert result.total_score_percent == 33
    assert result.finished_at is not None
    assert len(result.sentences) == 3
    assert result.sentences[0].attempts == 2

    with pytest.raises(SessionAlreadyFinishedError):
        await finish.execute(user_id, started.session_id)
