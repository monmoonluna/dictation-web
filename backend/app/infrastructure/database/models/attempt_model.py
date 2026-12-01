"""SQLAlchemy ORM model for attempts."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base


class AttemptModel(Base):
    """Persistence model for learner sentence attempts."""

    __tablename__ = "attempts"
    __table_args__ = (
        CheckConstraint("score >= 0 AND score <= 1", name="ck_attempts_score_range"),
        Index("ix_attempts_user_created", "user_id", "created_at"),
        Index("ix_attempts_user_lesson_created", "user_id", "lesson_id", "created_at"),
        Index(
            "ix_attempts_session_sentence_created",
            "session_id",
            "sentence_index",
            "created_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "practice_sessions.id",
            name="fk_attempts_session_id_practice_sessions",
            ondelete="CASCADE",
        ),
        nullable=True,
    )
    lesson_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lessons.id", name="fk_attempts_lesson_id_lessons", ondelete="SET NULL"),
        nullable=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", name="fk_attempts_user_id_users", ondelete="CASCADE"),
        nullable=False,
    )
    sentence_index: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )
    reference_text: Mapped[str] = mapped_column(Text, nullable=False)
    typed_text: Mapped[str] = mapped_column(Text, nullable=False)
    score: Mapped[float] = mapped_column(Float, nullable=False)
    strategy_name: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    hints_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    word_diff: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
    )
    cloze_indexes: Mapped[list[int]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
