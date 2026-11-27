"""Sample SentenceReader providing deterministic lessons before Lesson module integration."""

from uuid import UUID

from app.domain.ports.sentence_reader import ReferenceSentence, SentenceReader

LESSON_A1_ID = UUID("00000000-0000-0000-0000-0000000000a1")
LESSON_A2_ID = UUID("00000000-0000-0000-0000-0000000000a2")

_SAMPLE_SENTENCES: list[ReferenceSentence] = [
    ReferenceSentence(
        id=UUID("00000000-0000-0000-0000-00000000a101"),
        lesson_id=LESSON_A1_ID,
        text="She sells sea shells by the sea shore.",
        start_seconds=0.0,
        end_seconds=3.5,
    ),
    ReferenceSentence(
        id=UUID("00000000-0000-0000-0000-00000000a102"),
        lesson_id=LESSON_A1_ID,
        text="The quick brown fox jumps over the lazy dog.",
        start_seconds=3.5,
        end_seconds=7.0,
    ),
    ReferenceSentence(
        id=UUID("00000000-0000-0000-0000-00000000a103"),
        lesson_id=LESSON_A1_ID,
        text="I don't know what to say.",
        start_seconds=7.0,
        end_seconds=9.5,
    ),
    ReferenceSentence(
        id=UUID("00000000-0000-0000-0000-00000000a201"),
        lesson_id=LESSON_A2_ID,
        text="Practice makes perfect.",
        start_seconds=0.0,
        end_seconds=2.0,
    ),
    ReferenceSentence(
        id=UUID("00000000-0000-0000-0000-00000000a202"),
        lesson_id=LESSON_A2_ID,
        text="Learning English is fun and rewarding.",
        start_seconds=2.0,
        end_seconds=5.0,
    ),
    ReferenceSentence(
        id=UUID("00000000-0000-0000-0000-00000000a203"),
        lesson_id=LESSON_A2_ID,
        text="Can you help me with this problem?",
        start_seconds=5.0,
        end_seconds=8.0,
    ),
]


class SampleSentenceReader(SentenceReader):
    """In-memory SentenceReader backed by fixed sample lessons."""

    def __init__(self, sentences: list[ReferenceSentence] | None = None) -> None:
        items = sentences if sentences is not None else _SAMPLE_SENTENCES
        self._by_id: dict[UUID, ReferenceSentence] = {s.id: s for s in items}
        self._by_lesson: dict[UUID, list[ReferenceSentence]] = {}
        for s in items:
            self._by_lesson.setdefault(s.lesson_id, []).append(s)

    async def get_sentence(self, sentence_id: UUID) -> ReferenceSentence | None:
        return self._by_id.get(sentence_id)

    async def list_by_lesson(self, lesson_id: UUID) -> list[ReferenceSentence]:
        return list(self._by_lesson.get(lesson_id, []))
