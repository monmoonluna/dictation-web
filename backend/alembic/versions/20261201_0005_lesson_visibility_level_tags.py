"""add visibility, level and tags to lessons

Revision ID: 0005_lesson_visibility
Revises: 0003_lessons_sentences
Create Date: 2026-12-01

0004 is reserved for C's `jobs` table (see docs/api-contract.md section 5), so
this one is 0005. When 0004 merges first, nothing here changes: that migration
sets its own `down_revision` to this one, keeping a single head.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005_lesson_visibility"
down_revision: str | None = "0003_lessons_sentences"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # server_default on all three: the table already holds rows, and a NOT NULL
    # column without one fails on a non-empty table.
    op.add_column(
        "lessons",
        sa.Column(
            "visibility",
            sa.String(length=20),
            nullable=False,
            server_default="private",
        ),
    )
    op.add_column("lessons", sa.Column("level", sa.String(length=2), nullable=True))
    op.add_column(
        "lessons",
        sa.Column(
            "tags",
            postgresql.ARRAY(sa.String(length=50)),
            nullable=False,
            server_default="{}",
        ),
    )

    op.create_index(op.f("ix_lessons_visibility"), "lessons", ["visibility"])
    op.create_index(op.f("ix_lessons_level"), "lessons", ["level"])
    # GIN is what makes `tags @> ARRAY['news']` an index scan instead of a
    # sequential scan over every lesson.
    op.create_index(
        "ix_lessons_tags",
        "lessons",
        ["tags"],
        postgresql_using="gin",
    )


def downgrade() -> None:
    op.drop_index("ix_lessons_tags", table_name="lessons")
    op.drop_index(op.f("ix_lessons_level"), table_name="lessons")
    op.drop_index(op.f("ix_lessons_visibility"), table_name="lessons")
    op.drop_column("lessons", "tags")
    op.drop_column("lessons", "level")
    op.drop_column("lessons", "visibility")
