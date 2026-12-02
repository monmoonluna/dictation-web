"""Unit tests for SubmitAttempt use case."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.application.use_cases.practice.start_session import StartSession
from app.application.use_cases.practice.submit_attempt import SubmitAttempt
from app.domain.exceptions.errors import LessonNotFoundError
from app.domain.exceptions.practice_errors import (
    SentenceNotFoundError,
    SessionAlreadyFinishedError,
    SessionNotFoundError,
)
from app.domain.value_objects.reference_sentence import ReferenceSentence
from tests.fakes.in_memory_practice import (
    InMemoryAttemptRepository,
    InMemoryPracticeSessionRepository,
    InMemorySentenceReader,
)


async def test_submit_attempt_golden_and_retry() -> None:
    user_id = uuid4()
    lesson_id = uuid4()
    session_repo = InMemoryPracticeSessionRepository()
    attempt_repo = InMemoryAttemptRepository()
    reader = InMemorySentenceReader(
        [
            ReferenceSentence(
                lesson_id=lesson_id,
                index=0,
                text="She sells sea shells by the sea shore.",
                start_seconds=0.0,
                end_seconds=3.5,
            )
        ]
    )

    started = await StartSession(session_repo, reader).execute(user_id, lesson_id)
    submit = SubmitAttempt(session_repo, attempt_repo, reader)

    first = await submit.execute(
        user_id, 0, "she sell sea shells by sea shore", session_id=started.session_id
    )
    assert first.score == pytest.approx(0.75)
    assert first.score_percent == 75
    assert first.error_summary == {"correct": 6, "wrong": 1, "missing": 1, "extra": 0}

    second = await submit.execute(
        user_id, 0, "She sells sea shells by the sea shore.", session_id=started.session_id
    )
    assert second.score == 1.0
    assert len(await attempt_repo.list_by_session(started.session_id)) == 2


async def test_submit_attempt_access_control_and_finished_guard() -> None:
    user_id = uuid4()
    other_user = uuid4()
    lesson_id = uuid4()
    session_repo = InMemoryPracticeSessionRepository()
    attempt_repo = InMemoryAttemptRepository()
    reader = InMemorySentenceReader(
        [
            ReferenceSentence(
                lesson_id=lesson_id, index=0, text="Hi", start_seconds=0.0, end_seconds=1.0
            )
        ]
    )

    started = await StartSession(session_repo, reader).execute(user_id, lesson_id)
    submit = SubmitAttempt(session_repo, attempt_repo, reader)

    with pytest.raises(SessionNotFoundError):
        await submit.execute(other_user, 0, "hi", session_id=started.session_id)

    with pytest.raises(SentenceNotFoundError):
        await submit.execute(user_id, 99, "hi", session_id=started.session_id)

    await session_repo.update(started.session_id, {"finished_at": datetime.now(UTC)})
    with pytest.raises(SessionAlreadyFinishedError):
        await submit.execute(user_id, 0, "hi", session_id=started.session_id)


async def test_submit_attempt_raises_lesson_not_found_when_session_lesson_deleted() -> None:
    user_id = uuid4()
    lesson_id = uuid4()
    session_repo = InMemoryPracticeSessionRepository()
    attempt_repo = InMemoryAttemptRepository()
    reader = InMemorySentenceReader(
        [
            ReferenceSentence(
                lesson_id=lesson_id, index=0, text="Hi", start_seconds=0.0, end_seconds=1.0
            )
        ]
    )

    started = await StartSession(session_repo, reader).execute(user_id, lesson_id)
    await session_repo.update(started.session_id, {"lesson_id": None})
    submit = SubmitAttempt(session_repo, attempt_repo, reader)

    with pytest.raises(LessonNotFoundError):
        await submit.execute(user_id, 0, "hi", session_id=started.session_id)
