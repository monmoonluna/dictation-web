"""Unit tests for StartSession use case."""

from uuid import uuid4

import pytest

from app.application.use_cases.practice.start_session import StartSession
from app.domain.exceptions.practice_errors import (
    LessonEmptyError,
    ModeNotSupportedError,
    UnknownScoringStrategyError,
)
from app.domain.value_objects.reference_sentence import ReferenceSentence
from tests.fakes.in_memory_practice import (
    InMemoryPracticeSessionRepository,
    InMemorySentenceReader,
)


async def test_start_session_success() -> None:
    lesson_id = uuid4()
    session_repo = InMemoryPracticeSessionRepository()
    reader = InMemorySentenceReader(
        [
            ReferenceSentence(
                lesson_id=lesson_id,
                index=0,
                text="I don't know what to say.",
                start_seconds=0.0,
                end_seconds=2.5,
            )
        ]
    )

    result = await StartSession(session_repo, reader).execute(
        user_id=uuid4(),
        lesson_id=lesson_id,
        mode="cloze",
        difficulty="normal",
    )

    assert result.strategy == "word_by_word"
    assert len(result.sentences) == 1
    assert result.sentences[0].index == 0
    # "I don't know what to say." has 6 raw whitespace-delimited tokens (0..5)
    assert result.sentences[0].cloze_indexes == [1, 4]
    assert all(idx < 6 for idx in result.sentences[0].cloze_indexes)
    assert not hasattr(result.sentences[0], "text")
    assert not hasattr(result.sentences[0], "id")


async def test_start_session_rejects_invalid_mode_unknown_strategy_and_empty_lesson() -> None:
    lesson_id = uuid4()
    use_case = StartSession(InMemoryPracticeSessionRepository(), InMemorySentenceReader([]))

    with pytest.raises(ModeNotSupportedError):
        await use_case.execute(uuid4(), lesson_id, mode="invalid_mode")

    with pytest.raises(UnknownScoringStrategyError):
        await use_case.execute(uuid4(), lesson_id, strategy_name="bad_strategy")

    with pytest.raises(LessonEmptyError):
        await use_case.execute(uuid4(), lesson_id)
