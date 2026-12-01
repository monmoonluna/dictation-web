"""Deterministic demo lessons and sentences for testing without Lesson module."""

from uuid import UUID

from app.domain.value_objects.reference_sentence import ReferenceSentence

LESSON_A1_ID = UUID("00000000-0000-0000-0000-0000000000a1")
LESSON_A2_ID = UUID("00000000-0000-0000-0000-0000000000a2")
LESSON_A3_ID = UUID("00000000-0000-0000-0000-0000000000a3")

DEMO_SENTENCES: list[ReferenceSentence] = [
    ReferenceSentence(
        lesson_id=LESSON_A1_ID,
        index=0,
        text="She sells sea shells by the sea shore.",
        start_seconds=0.0,
        end_seconds=3.5,
    ),
    ReferenceSentence(
        lesson_id=LESSON_A1_ID,
        index=1,
        text="The quick brown fox jumps over the lazy dog.",
        start_seconds=3.5,
        end_seconds=7.0,
    ),
    ReferenceSentence(
        lesson_id=LESSON_A1_ID,
        index=2,
        text="I don't know what to say.",
        start_seconds=7.0,
        end_seconds=9.5,
    ),
    ReferenceSentence(
        lesson_id=LESSON_A2_ID,
        index=0,
        text="Practice makes perfect.",
        start_seconds=0.0,
        end_seconds=2.0,
    ),
    ReferenceSentence(
        lesson_id=LESSON_A2_ID,
        index=1,
        text="Learning English is fun and rewarding.",
        start_seconds=2.0,
        end_seconds=5.0,
    ),
    ReferenceSentence(
        lesson_id=LESSON_A2_ID,
        index=2,
        text="Can you help me with this problem?",
        start_seconds=5.0,
        end_seconds=8.0,
    ),
    ReferenceSentence(
        lesson_id=LESSON_A3_ID,
        index=0,
        text="I can't believe it's already December.",
        start_seconds=0.0,
        end_seconds=3.0,
    ),
    ReferenceSentence(
        lesson_id=LESSON_A3_ID,
        index=1,
        text="They're going to visit their grandparents next week.",
        start_seconds=3.0,
        end_seconds=6.5,
    ),
    ReferenceSentence(
        lesson_id=LESSON_A3_ID,
        index=2,
        text="We've been learning English for three years.",
        start_seconds=6.5,
        end_seconds=10.0,
    ),
    ReferenceSentence(
        lesson_id=LESSON_A3_ID,
        index=3,
        text="What time does the train leave tomorrow morning?",
        start_seconds=10.0,
        end_seconds=14.0,
    ),
    ReferenceSentence(
        lesson_id=LESSON_A3_ID,
        index=4,
        text="He said he'd call me back, but he never did.",
        start_seconds=14.0,
        end_seconds=18.0,
    ),
    ReferenceSentence(
        lesson_id=LESSON_A3_ID,
        index=5,
        text="Thank you very much for your help today.",
        start_seconds=18.0,
        end_seconds=21.0,
    ),
]
