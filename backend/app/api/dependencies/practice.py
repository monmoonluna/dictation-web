"""FastAPI dependencies for practice endpoints."""

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.facades.lesson_facade import LessonFacade
from app.application.facades.practice_facade import PracticeFacade
from app.domain.ports.sentence_reader import SentenceReader
from app.infrastructure.database.repositories.sqlalchemy_attempt_repository import (
    SqlAlchemyAttemptRepository,
)
from app.infrastructure.database.repositories.sqlalchemy_practice_session_repository import (
    SqlAlchemyPracticeSessionRepository,
)
from app.infrastructure.database.session import get_db
from app.infrastructure.practice.sqlalchemy_sentence_reader import SqlAlchemySentenceReader


def get_sentence_reader(db: AsyncSession = Depends(get_db)) -> SentenceReader:
    """Provide SQLAlchemy SentenceReader backed by the lessons/sentences tables."""
    return SqlAlchemySentenceReader(db)


def get_practice_facade(
    db: AsyncSession = Depends(get_db),
    sentence_reader: SentenceReader = Depends(get_sentence_reader),
) -> PracticeFacade:
    """Construct PracticeFacade wired to SQLAlchemy repositories."""
    return PracticeFacade(
        session_repo=SqlAlchemyPracticeSessionRepository(db),
        attempt_repo=SqlAlchemyAttemptRepository(db),
        sentence_reader=sentence_reader,
    )


def get_lesson_facade(
    db: AsyncSession = Depends(get_db),
    sentence_reader: SentenceReader = Depends(get_sentence_reader),
) -> LessonFacade:
    """Construct LessonFacade wired to SQLAlchemy repositories."""
    return LessonFacade(
        session_repo=SqlAlchemyPracticeSessionRepository(db),
        attempt_repo=SqlAlchemyAttemptRepository(db),
        sentence_reader=sentence_reader,
    )
