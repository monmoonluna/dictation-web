"""create the jobs table

Revision ID: 0004_jobs
Revises: 0005_lesson_visibility
Create Date: 2026-12-01

Number 0004 was reserved for C's `jobs` table (docs/api-contract.md section 5).
0005 (A) merged first, so, as its docstring asks, this migration revises 0005:
the chain is 0003 -> 0005 -> 0004 and there is a single head.

Schema agreed in PR #15 (see JobModel's docstring for the reasons).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_jobs"
down_revision: str | None = "0005_lesson_visibility"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "jobs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "lesson_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("lessons.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "owner_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("error_kind", sa.String(length=20), nullable=True),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(op.f("ix_jobs_lesson_id"), "jobs", ["lesson_id"])
    op.create_index(op.f("ix_jobs_owner_id"), "jobs", ["owner_id"])
    op.create_index(op.f("ix_jobs_status"), "jobs", ["status"])
    # One running job per lesson. Written as NOT IN (finished statuses), as agreed
    # with A: a status added later counts as running, so the rule cannot silently lapse.
    op.create_index(
        "uq_jobs_one_running_per_lesson",
        "jobs",
        ["lesson_id"],
        unique=True,
        postgresql_where=sa.text("status NOT IN ('DONE', 'FAILED', 'CANCELLED')"),
    )


def downgrade() -> None:
    op.drop_index("uq_jobs_one_running_per_lesson", table_name="jobs")
    op.drop_index(op.f("ix_jobs_status"), table_name="jobs")
    op.drop_index(op.f("ix_jobs_owner_id"), table_name="jobs")
    op.drop_index(op.f("ix_jobs_lesson_id"), table_name="jobs")
    op.drop_table("jobs")
