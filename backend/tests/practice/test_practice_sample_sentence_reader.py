"""Unit tests for SampleSentenceReader and demo_data."""

from uuid import UUID, uuid4

from app.infrastructure.practice.demo_data import (
    LESSON_A1_ID,
    LESSON_A2_ID,
    LESSON_A3_ID,
)
from app.infrastructure.practice.sample_sentence_reader import SampleSentenceReader


async def test_sample_sentence_reader_returns_all_demo_lessons() -> None:
    reader = SampleSentenceReader()

    a1 = await reader.list_by_lesson(LESSON_A1_ID)
    a2 = await reader.list_by_lesson(LESSON_A2_ID)
    a3 = await reader.list_by_lesson(LESSON_A3_ID)

    assert len(a1) == 3
    assert len(a2) == 3
    assert len(a3) == 6
    assert a1[0].id == UUID("00000000-0000-0000-0000-00000000a101")
    assert a3[0].id == UUID("00000000-0000-0000-0000-00000000a301")

    for sentences in (a1, a2, a3):
        for idx, sentence in enumerate(sentences):
            assert sentence.start_seconds < sentence.end_seconds
            if idx > 0:
                assert sentence.start_seconds >= sentences[idx - 1].end_seconds

    assert await reader.get_sentence(a3[0].id) == a3[0]
    assert await reader.get_sentence(uuid4()) is None
