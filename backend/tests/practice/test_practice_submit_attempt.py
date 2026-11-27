"""Unit tests for SubmitAttempt use case."""

from uuid import uuid4

import pytest

from app.application.use_cases.practice.start_session import StartSession
from app.application.use_cases.practice.submit_attempt import SubmitAttempt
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
    sentence_id = uuid4()
    session_repo = InMemoryPracticeSessionRepository()
    attempt_repo = InMemoryAttemptRepository()
    reader = InMemorySentenceReader(
        [
            ReferenceSentence(
                id=sentence_id,
                lesson_id=lesson_id,
                text="She sells sea shells by the sea shore.",
                start_seconds=0.0,
                end_seconds=3.5,
            )
        ]
    )

    started = await StartSession(session_repo, reader).execute(user_id, lesson_id)
    submit = SubmitAttempt(session_repo, attempt_repo, reader)

    first = await submit.execute(
        user_id, started.session_id, sentence_id, "she sell sea shells by sea shore"
    )
    assert first.score == pytest.approx(0.75)
    assert first.score_percent == 75
    assert first.error_summary == {"correct": 6, "wrong": 1, "missing": 1, "extra": 0}

    second = await submit.execute(
        user_id, started.session_id, sentence_id, "She sells sea shells by the sea shore."
    )
    assert second.score == 1.0
    assert len(await attempt_repo.list_by_session(started.session_id)) == 2


async def test_submit_attempt_access_control_and_finished_guard() -> None:
    user_id = uuid4()
    other_user = uuid4()
    lesson_id = uuid4()
    sentence_id = uuid4()
    session_repo = InMemoryPracticeSessionRepository()
    attempt_repo = InMemoryAttemptRepository()
    reader = InMemorySentenceReader(
        [
            ReferenceSentence(
                id=sentence_id, lesson_id=lesson_id, text="Hi", start_seconds=0.0, end_seconds=1.0
            )
        ]
    )

    started = await StartSession(session_repo, reader).execute(user_id, lesson_id)
    submit = SubmitAttempt(session_repo, attempt_repo, reader)

    with pytest.raises(SessionNotFoundError):
        await submit.execute(other_user, started.session_id, sentence_id, "hi")

    with pytest.raises(SentenceNotFoundError):
        await submit.execute(user_id, started.session_id, uuid4(), "hi")

    from datetime import UTC, datetime

    await session_repo.update(started.session_id, {"finished_at": datetime.now(UTC)})
    with pytest.raises(SessionAlreadyFinishedError):
        await submit.execute(user_id, started.session_id, sentence_id, "hi")
