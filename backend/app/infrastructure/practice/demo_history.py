"""Deterministic generator of multi-day practice history for demo and testing."""

import random
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID, uuid5

from app.domain.entities.attempt import Attempt, AttemptStatus
from app.domain.entities.practice_session import PracticeMode, PracticeSession
from app.domain.services.text_normalizer import TextNormalizer
from app.domain.services.word_aligner import WordAligner, count_ops
from app.domain.value_objects.reference_sentence import ReferenceSentence

_NAMESPACE = UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8")


def _corrupt_sentence(tokens: list[str], error_rate: float, rng: random.Random) -> list[str]:
    """Introduce deterministic wrong/missing word errors so mistakes repeat."""
    if not tokens:
        return []
    result: list[str] = []
    for idx, tok in enumerate(tokens):
        # Always allow occasional mistakes on longer words so top_mistakes has clear repeats.
        roll = rng.random()
        if roll < error_rate * 0.6:
            # Substitute with a slightly misspelled variant.
            result.append(tok[:-1] if len(tok) > 2 else "um")
        elif roll < error_rate and idx > 0:
            # Drop the word (missing).
            continue
        else:
            result.append(tok)
    return result or [tokens[0]]


def generate_demo_history(
    user_id: UUID,
    sentences: list[ReferenceSentence],
    days: int = 14,
    seed: int = 42,
    today: date | None = None,
) -> tuple[list[PracticeSession], list[Attempt]]:
    """Generate `days` of deterministic practice history with 1 rest day and improving scores."""
    if days < 3 or not sentences:
        return ([], [])

    rng = random.Random(seed)
    normalizer = TextNormalizer()
    aligner = WordAligner()
    end_day = today or datetime.now(UTC).date()
    rest_offset = days // 3  # e.g. day 4 out of 14 is skipped to break streak once

    sessions: list[PracticeSession] = []
    attempts: list[Attempt] = []
    lesson_id = sentences[0].lesson_id

    for offset in range(days - 1, -1, -1):
        if offset == rest_offset:
            continue

        day = end_day - timedelta(days=offset)
        progress_ratio = (days - 1 - offset) / max(days - 1, 1)
        error_rate = max(0.05, 0.45 - 0.35 * progress_ratio)

        started_at = datetime.combine(day, time(9, 0, tzinfo=UTC))
        day_key = day.isoformat()
        session_id = uuid5(_NAMESPACE, f"{user_id}:{seed}:session:{day_key}")

        day_scores: list[float] = []
        hint_counts: dict[str, int] = {}
        for idx, sentence in enumerate(sentences):
            ref_tokens = normalizer.tokenize(sentence.text)
            hyp_tokens = _corrupt_sentence(ref_tokens, error_rate, rng)
            diff = aligner.align(ref_tokens, hyp_tokens)
            counts = count_ops(diff)
            max_words = max(len(ref_tokens), len(hyp_tokens), 1)
            score = counts["correct"] / max_words
            day_scores.append(score)
            hints_used = 1 if error_rate > 0.3 and idx == 0 else 0
            if hints_used:
                hint_counts[str(sentence.index)] = hints_used

            attempts.append(
                Attempt(
                    id=uuid5(_NAMESPACE, f"{user_id}:{seed}:attempt:{day_key}:{idx}"),
                    session_id=session_id,
                    lesson_id=lesson_id,
                    user_id=user_id,
                    sentence_index=sentence.index,
                    reference_text=sentence.text,
                    typed_text=" ".join(hyp_tokens),
                    score=score,
                    strategy_name="word_by_word",
                    status=AttemptStatus.SUBMITTED,
                    hints_used=hints_used,
                    word_diff=diff,
                    created_at=started_at + timedelta(minutes=idx + 1),
                )
            )

        avg_score = sum(day_scores) / len(day_scores)
        sessions.append(
            PracticeSession(
                id=session_id,
                user_id=user_id,
                lesson_id=lesson_id,
                mode=PracticeMode.FULL,
                strategy_name="word_by_word",
                difficulty=None,
                started_at=started_at,
                finished_at=started_at + timedelta(minutes=len(sentences) + 1),
                total_score=avg_score,
                hint_counts=hint_counts,
            )
        )

    return (sessions, attempts)
