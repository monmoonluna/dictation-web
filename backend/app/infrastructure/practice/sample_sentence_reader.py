"""Sample SentenceReader providing deterministic lessons before Lesson module integration."""

from uuid import UUID

from app.domain.ports.sentence_reader import ReferenceSentence, SentenceReader
from app.infrastructure.practice.demo_data import (
    DEMO_SENTENCES,
    LESSON_A1_ID,
    LESSON_A2_ID,
    LESSON_A3_ID,
)

__all__ = [
    "LESSON_A1_ID",
    "LESSON_A2_ID",
    "LESSON_A3_ID",
    "SampleSentenceReader",
]


class SampleSentenceReader(SentenceReader):
    """In-memory SentenceReader backed by fixed demo lessons."""

    def __init__(self, sentences: list[ReferenceSentence] | None = None) -> None:
        items = sentences if sentences is not None else DEMO_SENTENCES
        self._by_id: dict[UUID, ReferenceSentence] = {s.id: s for s in items}
        self._by_lesson: dict[UUID, list[ReferenceSentence]] = {}
        for s in items:
            self._by_lesson.setdefault(s.lesson_id, []).append(s)

    async def get_sentence(self, sentence_id: UUID) -> ReferenceSentence | None:
        return self._by_id.get(sentence_id)

    async def list_by_lesson(self, lesson_id: UUID) -> list[ReferenceSentence]:
        return list(self._by_lesson.get(lesson_id, []))
