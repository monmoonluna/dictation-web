"""SQLAlchemy ORM model for attempt_word_errors."""

import uuid

from sqlalchemy import ForeignKey, Index, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base


class AttemptWordErrorModel(Base):
    """Persistence model for non-correct words extracted from attempts."""

    __tablename__ = "attempt_word_errors"
    __table_args__ = (
        Index("ix_attempt_word_errors_attempt", "attempt_id"),
        Index("ix_attempt_word_errors_expected", "expected_word"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    attempt_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "attempts.id",
            name="fk_attempt_word_errors_attempt_id_attempts",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    expected_word: Mapped[str | None] = mapped_column(String(128), nullable=True)
    typed_word: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error_type: Mapped[str] = mapped_column(String(32), nullable=False)
