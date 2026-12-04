"""The Alembic chain must stay a single line: two heads would make `upgrade head` fail.

0005 (A) merged before 0004 (C, the jobs table), so by the agreement written in
0005's docstring, 0004 revises 0005. No database is needed to check the chain.
"""

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

BACKEND = Path(__file__).resolve().parent.parent


def script() -> ScriptDirectory:
    return ScriptDirectory.from_config(Config(str(BACKEND / "alembic.ini")))


def test_the_migration_chain_has_a_single_head() -> None:
    assert script().get_heads() == ["0007_lesson_source_type"]


def test_the_jobs_migration_comes_after_the_lesson_visibility_one() -> None:
    jobs = script().get_revision("0004_jobs")

    assert jobs is not None
    assert jobs.down_revision == "0005_lesson_visibility"
