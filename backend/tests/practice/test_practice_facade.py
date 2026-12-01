"""Tests for PracticeFacade."""

from uuid import uuid4

import pytest

from app.application.facades.practice_facade import PracticeFacade
from app.domain.value_objects.reference_sentence import ReferenceSentence
from tests.fakes.in_memory_practice import (
    InMemoryAttemptRepository,
    InMemoryPracticeSessionRepository,
    InMemorySentenceReader,
)


async def test_practice_facade_full_flow() -> None:
    user_id = uuid4()
    lesson_id = uuid4()
    reader = InMemorySentenceReader(
        [
            ReferenceSentence(
                lesson_id=lesson_id, index=0, text="Hello world", start_seconds=0.0, end_seconds=1.0
            ),
            ReferenceSentence(
                lesson_id=lesson_id,
                index=1,
                text="Good morning",
                start_seconds=1.0,
                end_seconds=2.0,
            ),
        ]
    )
    facade = PracticeFacade(
        InMemoryPracticeSessionRepository(),
        InMemoryAttemptRepository(),
        reader,
    )

    started = await facade.start(user_id, lesson_id)
    hint = await facade.hint(user_id, started.session_id, 0, level=1)
    assert hint.text == "2 words"

    submitted = await facade.submit(user_id, started.session_id, 0, "hello world")
    assert submitted.score == 1.0
    assert submitted.hints_used == 1

    skipped = await facade.skip(user_id, started.session_id, 1)
    assert skipped.score == 0.0

    finished = await facade.finish(user_id, started.session_id)
    assert finished.total_score == pytest.approx(0.5)
    assert finished.total_score_percent == 50
