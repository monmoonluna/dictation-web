"""The `jobs` table: the stored form of the `Job` entity.

Schema agreed with A in PR #15 (PART_C_DESIGN.md, A <-> C):
- `lesson_id` NOT NULL, ON DELETE CASCADE: deleting a lesson removes its jobs.
- `status` / `error_kind` as String(20), not a native Postgres ENUM, like
  `lessons.status`: adding a status later needs no ALTER TYPE.
- No `progress` column: progress lives in Redis; `status` is the durable truth.
- At most one running job per lesson, enforced by a partial unique index written
  as NOT IN (finished statuses), so a status added later counts as running.

`updated_at` has no `onupdate`: the entity stamps it together with `version`, so
the database must not stamp it a second time.
"""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base

FINISHED_STATUSES = ("DONE", "FAILED", "CANCELLED")


class JobModel(Base):
    __tablename__ = "jobs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    lesson_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lessons.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    owner_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_kind: Mapped[str | None] = mapped_column(String(20), nullable=True)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        Index(
            "uq_jobs_one_running_per_lesson",
            "lesson_id",
            unique=True,
            postgresql_where=text(
                "status NOT IN (" + ", ".join(f"'{s}'" for s in FINISHED_STATUSES) + ")"
            ),
        ),
    )
