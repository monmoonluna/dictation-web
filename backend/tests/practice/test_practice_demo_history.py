"""Unit tests for deterministic demo history generator."""

from datetime import date
from uuid import uuid4

from app.domain.services.streak import compute_streak
from app.domain.value_objects.word_diff import WordOp
from app.infrastructure.practice.demo_data import LESSON_A1_ID
from app.infrastructure.practice.demo_history import generate_demo_history
from app.infrastructure.practice.sample_sentence_reader import SampleSentenceReader


async def test_generate_demo_history_is_deterministic_with_rest_day_and_repeats() -> None:
    user_id = uuid4()
    sentences = await SampleSentenceReader().list_by_lesson(LESSON_A1_ID)
    today = date(2026, 11, 28)

    s1, a1 = generate_demo_history(user_id, sentences, days=14, seed=42, today=today)
    s2, a2 = generate_demo_history(user_id, sentences, days=14, seed=42, today=today)

    assert s1 == s2
    assert a1 == a2
    assert len(s1) == 13  # 14 days minus 1 rest day
    assert len(a1) == 13 * len(sentences)
    assert all(0.0 <= att.score <= 1.0 for att in a1)

    days = [att.created_at.date() for att in a1]
    current_streak, longest_streak = compute_streak(days, today)
    assert current_streak < longest_streak

    mistake_words = [
        item.expected
        for att in a1
        for item in att.word_diff
        if item.op in (WordOp.WRONG, WordOp.MISSING) and item.expected is not None
    ]
    assert len(mistake_words) > len(set(mistake_words))
