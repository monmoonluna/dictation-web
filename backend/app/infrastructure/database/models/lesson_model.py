import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, Index, String, Text, func
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.domain.value_objects.lesson_status import LessonStatus
from app.domain.value_objects.lesson_visibility import LessonVisibility
from app.domain.value_objects.source_type import SourceType
from app.infrastructure.database.base import Base
from app.infrastructure.database.models.sentence_model import SentenceModel

_ALLOWED_SOURCE_TYPES = ", ".join(f"'{member.value}'" for member in SourceType)


class LessonModel(Base):
    __tablename__ = "lessons"
    __table_args__ = (
        CheckConstraint(
            f"source_type IN ({_ALLOWED_SOURCE_TYPES})",
            name="ck_lessons_source_type",
        ),
        # Declared here as well as in migration 0005: an index the model does
        # not know about is one `alembic check` reports as a difference, and
        # the next autogenerate would emit a `drop_index` for it.
        Index("ix_lessons_tags", "tags", postgresql_using="gin"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    owner_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    title: Mapped[str] = mapped_column(String(200), nullable=False)

    status: Mapped[str] = mapped_column(
        String(20),
        default=LessonStatus.DRAFT.value,
        server_default=LessonStatus.DRAFT.value,
        nullable=False,
        index=True,
    )

    source_type: Mapped[str] = mapped_column(String(20), nullable=False)
    media_path: Mapped[str] = mapped_column(String(500), nullable=False)
    language: Mapped[str] = mapped_column(String(10), nullable=False)

    duration_seconds: Mapped[float] = mapped_column(
        Float,
        default=0.0,
        server_default="0",
        nullable=False,
    )

    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    visibility: Mapped[str] = mapped_column(
        String(20),
        default=LessonVisibility.PRIVATE.value,
        server_default=LessonVisibility.PRIVATE.value,
        nullable=False,
        index=True,
    )

    level: Mapped[str | None] = mapped_column(String(2), nullable=True, index=True)

    # A Postgres ARRAY with a GIN index rather than a lesson_tags table:
    # fewer moving parts, and `tags @> ARRAY[...]` still uses the index.
    tags: Mapped[list[str]] = mapped_column(
        ARRAY(String(50)),
        default=list,
        server_default="{}",
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    # `lazy="selectin"` on purpose: the default lazy load would fire a
    # synchronous query outside the async context and raise MissingGreenlet,
    # exactly the bug week 4 hit on `updated_at`.
    sentences: Mapped[list[SentenceModel]] = relationship(
        back_populates="lesson",
        cascade="all, delete-orphan",
        order_by="SentenceModel.index",
        lazy="selectin",
    )
