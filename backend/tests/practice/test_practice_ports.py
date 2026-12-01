"""Contract tests for practice domain ports and their in-memory fakes."""

import inspect
from abc import ABC
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.domain.entities.attempt import Attempt, AttemptStatus
from app.domain.entities.practice_session import PracticeMode, PracticeSession
from app.domain.ports import (
    AttemptRepository,
    PracticeSessionRepository,
    SentenceReader,
)
from app.domain.value_objects.reference_sentence import ReferenceSentence
from tests.fakes.in_memory_practice import (
    InMemoryAttemptRepository,
    InMemoryPracticeSessionRepository,
    InMemorySentenceReader,
)

PRACTICE_PORTS = [PracticeSessionRepository, AttemptRepository, SentenceReader]


@pytest.mark.parametrize("port", PRACTICE_PORTS, ids=lambda p: p.__name__)
def test_practice_port_is_abstract_and_async(port: type) -> None:
    assert issubclass(port, ABC)
    assert port.__abstractmethods__
    for name in port.__abstractmethods__:
        assert inspect.iscoroutinefunction(getattr(port, name))


async def test_in_memory_practice_fakes_round_trip() -> None:
    session_repo = InMemoryPracticeSessionRepository()
    attempt_repo = InMemoryAttemptRepository()
    lesson_id = uuid4()
    user_id = uuid4()
    session_id = uuid4()

    reader = InMemorySentenceReader(
        [
            ReferenceSentence(
                lesson_id=lesson_id,
                index=0,
                text="Practice makes perfect.",
                start_seconds=0.0,
                end_seconds=2.0,
            )
        ]
    )

    session = PracticeSession(
        id=session_id,
        user_id=user_id,
        lesson_id=lesson_id,
        mode=PracticeMode.FULL,
        strategy_name="word_by_word",
        difficulty=None,
        started_at=datetime.now(UTC),
    )
    await session_repo.save(session)
    assert await session_repo.find_by_id(session_id) is not None

    attempt = Attempt(
        id=uuid4(),
        session_id=session_id,
        lesson_id=lesson_id,
        user_id=user_id,
        sentence_index=0,
        reference_text="practice makes perfect",
        typed_text="practice makes perfect",
        score=1.0,
        strategy_name="word_by_word",
        status=AttemptStatus.SUBMITTED,
        hints_used=0,
        word_diff=[],
        created_at=datetime.now(UTC),
    )
    await attempt_repo.save(attempt)
    assert len(await attempt_repo.list_by_session(session_id)) == 1
    lesson_attempts, lesson_total = await attempt_repo.list_by_lesson(user_id, lesson_id)
    assert len(lesson_attempts) == 1
    assert lesson_total == 1
    assert await attempt_repo.find_latest_by_session_and_sentence(session_id, 0)
    assert len(await reader.list_by_lesson(lesson_id)) == 1
