"""create practice tables

Revision ID: 0006_create_practice
Revises: 0005_lesson_visibility
Create Date: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006_create_practice"
down_revision: str | None = "0005_lesson_visibility"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "practice_sessions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("lesson_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("mode", sa.String(length=32), nullable=False),
        sa.Column("strategy_name", sa.String(length=64), nullable=False),
        sa.Column("difficulty", sa.String(length=32), nullable=True),
        sa.Column(
            "hint_counts",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("total_score", sa.Float(), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_practice_sessions_user_id_users",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["lesson_id"],
            ["lessons.id"],
            name="fk_practice_sessions_lesson_id_lessons",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_practice_sessions"),
    )
    op.create_index(
        "ix_practice_sessions_user_started",
        "practice_sessions",
        ["user_id", "started_at"],
        unique=False,
    )

    op.create_table(
        "attempts",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("lesson_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("sentence_index", sa.Integer(), nullable=False),
        sa.Column("reference_text", sa.Text(), nullable=False),
        sa.Column("typed_text", sa.Text(), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("strategy_name", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("hints_used", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column(
            "word_diff",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "cloze_indexes",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint("score >= 0 AND score <= 1", name="ck_attempts_score_range"),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["practice_sessions.id"],
            name="fk_attempts_session_id_practice_sessions",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_attempts_user_id_users",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["lesson_id"],
            ["lessons.id"],
            name="fk_attempts_lesson_id_lessons",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_attempts"),
    )
    op.create_index("ix_attempts_user_created", "attempts", ["user_id", "created_at"], unique=False)
    op.create_index(
        "ix_attempts_user_lesson_created",
        "attempts",
        ["user_id", "lesson_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_attempts_session_sentence_created",
        "attempts",
        ["session_id", "sentence_index", "created_at"],
        unique=False,
    )

    op.create_table(
        "attempt_word_errors",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("attempt_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("expected_word", sa.String(length=128), nullable=True),
        sa.Column("typed_word", sa.String(length=128), nullable=True),
        sa.Column("error_type", sa.String(length=32), nullable=False),
        sa.ForeignKeyConstraint(
            ["attempt_id"],
            ["attempts.id"],
            name="fk_attempt_word_errors_attempt_id_attempts",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_attempt_word_errors"),
    )
    op.create_index(
        "ix_attempt_word_errors_attempt",
        "attempt_word_errors",
        ["attempt_id"],
        unique=False,
    )
    op.create_index(
        "ix_attempt_word_errors_expected",
        "attempt_word_errors",
        ["expected_word"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_attempt_word_errors_expected", table_name="attempt_word_errors")
    op.drop_index("ix_attempt_word_errors_attempt", table_name="attempt_word_errors")
    op.drop_table("attempt_word_errors")

    op.drop_index("ix_attempts_session_sentence_created", table_name="attempts")
    op.drop_index("ix_attempts_user_lesson_created", table_name="attempts")
    op.drop_index("ix_attempts_user_created", table_name="attempts")
    op.drop_table("attempts")

    op.drop_index("ix_practice_sessions_user_started", table_name="practice_sessions")
    op.drop_table("practice_sessions")
