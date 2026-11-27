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
    sentence_id = uuid4()
    session_repo = InMemoryPracticeSessionRepository()
    reader = InMemorySentenceReader(
        [
            ReferenceSentence(
                id=sentence_id,
                lesson_id=lesson_id,
                text="Hidden text",
                start_seconds=0.0,
                end_seconds=2.5,
            )
        ]
    )

    result = await StartSession(session_repo, reader).execute(
        user_id=uuid4(),
        lesson_id=lesson_id,
    )

    assert result.strategy == "word_by_word"
    assert len(result.sentences) == 1
    assert result.sentences[0].id == sentence_id
    assert not hasattr(result.sentences[0], "text")


async def test_start_session_rejects_cloze_unknown_strategy_and_empty_lesson() -> None:
    lesson_id = uuid4()
    use_case = StartSession(InMemoryPracticeSessionRepository(), InMemorySentenceReader([]))

    with pytest.raises(ModeNotSupportedError):
        await use_case.execute(uuid4(), lesson_id, mode="cloze")

    with pytest.raises(UnknownScoringStrategyError):
        await use_case.execute(uuid4(), lesson_id, strategy_name="bad_strategy")

    with pytest.raises(LessonEmptyError):
        await use_case.execute(uuid4(), lesson_id)
