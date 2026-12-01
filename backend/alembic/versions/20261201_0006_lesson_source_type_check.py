"""constrain lessons.source_type to valid SourceType values

Revision ID: 0006_lesson_source_type
Revises: 0005_lesson_visibility
Create Date: 2026-12-01
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0006_lesson_source_type"
down_revision: str | None = "0005_lesson_visibility"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Rewrite legacy 'upload' rows before adding the CHECK constraint so
    # `alembic upgrade head` succeeds on existing dev/staging databases.
    op.execute("UPDATE lessons SET source_type = 'local_file' WHERE source_type = 'upload'")
    op.create_check_constraint(
        "ck_lessons_source_type",
        "lessons",
        "source_type IN ('local_file', 'youtube', 'podcast')",
    )


def downgrade() -> None:
    """Drop the CHECK constraint.

    Lossy: rows rewritten from 'upload' to 'local_file' by upgrade() are
    not restored, because the original value is not recorded.
    """
    op.drop_constraint("ck_lessons_source_type", "lessons", type_="check")
