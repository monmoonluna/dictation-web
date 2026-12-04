"""Seed multi-day demo lessons and practice history for dashboard and stats testing."""

import argparse
import asyncio
import sys
from uuid import UUID

from sqlalchemy import delete

from app.domain.value_objects.lesson_status import LessonStatus
from app.domain.value_objects.lesson_visibility import LessonVisibility
from app.domain.value_objects.source_type import SourceType
from app.infrastructure.config.settings import get_settings
from app.infrastructure.database.models.attempt_model import AttemptModel
from app.infrastructure.database.models.lesson_model import LessonModel
from app.infrastructure.database.models.practice_session_model import PracticeSessionModel
from app.infrastructure.database.models.sentence_model import SentenceModel
from app.infrastructure.database.repositories.sqlalchemy_attempt_repository import (
    SqlAlchemyAttemptRepository,
)
from app.infrastructure.database.repositories.sqlalchemy_practice_session_repository import (
    SqlAlchemyPracticeSessionRepository,
)
from app.infrastructure.database.session import get_session_factory
from app.infrastructure.practice.demo_data import (
    DEMO_SENTENCES,
    LESSON_A1_ID,
    LESSON_A2_ID,
    LESSON_A3_ID,
)
from app.infrastructure.practice.demo_history import generate_demo_history
from app.infrastructure.practice.sample_sentence_reader import SampleSentenceReader
from scripts.seed_dev_user import _seed_user

_DEMO_LESSON_TITLES: dict[UUID, str] = {
    LESSON_A1_ID: "Demo Lesson A1 - Sea Shells",
    LESSON_A2_ID: "Demo Lesson A2 - Practice Makes Perfect",
    LESSON_A3_ID: "Demo Lesson A3 - Contractions",
}


async def _ensure_demo_lessons(db, owner_id: UUID) -> None:
    by_lesson: dict[UUID, list] = {}
    for s in DEMO_SENTENCES:
        by_lesson.setdefault(s.lesson_id, []).append(s)

    for lesson_id, title in _DEMO_LESSON_TITLES.items():
        if await db.get(LessonModel, lesson_id) is not None:
            continue
        lesson_sentences = by_lesson.get(lesson_id, [])
        duration = max((s.end_seconds for s in lesson_sentences), default=0.0)
        db.add(
            LessonModel(
                id=lesson_id,
                owner_id=owner_id,
                title=title,
                status=LessonStatus.READY.value,
                visibility=LessonVisibility.PUBLIC.value,
                source_type=SourceType.LOCAL_FILE.value,
                media_path=f"demo/{lesson_id}.mp3",
                language="en",
                duration_seconds=duration,
                sentences=[
                    SentenceModel(
                        lesson_id=lesson_id,
                        index=s.index,
                        text=s.text,
                        start_seconds=s.start_seconds,
                        end_seconds=s.end_seconds,
                    )
                    for s in lesson_sentences
                ],
            )
        )
    await db.flush()


async def _run_seed(email: str, days: int, seed: int, reset: bool) -> tuple[str, int, int]:
    if days < 3:
        raise ValueError(f"--days must be at least 3 (got {days}).")
    settings = get_settings()
    if settings.app_env not in {"development", "test"}:
        raise RuntimeError(
            f"Refusing to seed demo practice history when APP_ENV={settings.app_env!r} "
            "(allowed: development, test)."
        )

    user_id = await _seed_user(email=email, full_name="Dev Learner")
    sentences = await SampleSentenceReader().list_by_lesson(LESSON_A1_ID)
    sessions, attempts = generate_demo_history(
        user_id=user_id, sentences=sentences, days=days, seed=seed
    )

    session_factory = get_session_factory()
    async with session_factory() as db:
        await _ensure_demo_lessons(db, owner_id=user_id)

        if reset:
            await db.execute(delete(AttemptModel).where(AttemptModel.user_id == user_id))
            await db.execute(
                delete(PracticeSessionModel).where(PracticeSessionModel.user_id == user_id)
            )
            await db.flush()

        session_repo = SqlAlchemyPracticeSessionRepository(db)
        attempt_repo = SqlAlchemyAttemptRepository(db)

        inserted_sessions = 0
        for ses in sessions:
            if await session_repo.find_by_id(ses.id) is None:
                await session_repo.save(ses)
                inserted_sessions += 1

        inserted_attempts = 0
        for att in attempts:
            if await attempt_repo.find_by_id(att.id) is None:
                await attempt_repo.save(att)
                inserted_attempts += 1

        await db.commit()

    return (str(user_id), inserted_sessions, inserted_attempts)


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed multi-day demo practice history.")
    parser.add_argument("--email", default="dev@example.com")
    parser.add_argument("--days", type=int, default=14)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--reset", action="store_true", help="Delete existing sessions for user first"
    )
    args = parser.parse_args()

    try:
        uid, s_count, a_count = asyncio.run(_run_seed(args.email, args.days, args.seed, args.reset))
    except RuntimeError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc

    print(f"user_id={uid} sessions_inserted={s_count} attempts_inserted={a_count}")


if __name__ == "__main__":
    main()
