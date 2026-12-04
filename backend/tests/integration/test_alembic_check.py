"""Issue #51: after `upgrade head`, Alembic must see no difference on `lessons`.

An index created by a migration but absent from the model is a difference
Alembic reports, and the next `autogenerate` would write a `drop_index` for it.
`ix_lessons_tags`, the GIN index behind the tag filter, was exactly that.

The diff is the one `alembic check` runs, filtered to the lessons table: a
difference on another team's table is their issue, not a reason for this test
to fail.

Skipped unless TEST_DATABASE_URL points at a disposable database: this drops
and recreates the `public` schema.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest
import pytest_asyncio
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.infrastructure.database import models  # noqa: F401  (registers every model)
from app.infrastructure.database.base import Base

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")
BACKEND = Path(__file__).resolve().parents[2]

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set"),
]


def alembic(*args: str) -> subprocess.CompletedProcess[str]:
    """Run the real Alembic CLI, as a developer or CI would, against the test DB."""
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND,
        env={**os.environ, "DATABASE_URL": TEST_DATABASE_URL or ""},
        capture_output=True,
        text=True,
    )


@pytest_asyncio.fixture
async def migrated_database():
    engine = create_async_engine(TEST_DATABASE_URL)
    async with engine.begin() as connection:
        await connection.execute(text("DROP SCHEMA public CASCADE"))
        await connection.execute(text("CREATE SCHEMA public"))
    upgraded = alembic("upgrade", "head")
    assert upgraded.returncode == 0, upgraded.stdout + upgraded.stderr
    yield engine
    async with engine.begin() as connection:
        await connection.execute(text("DROP SCHEMA public CASCADE"))
        await connection.execute(text("CREATE SCHEMA public"))
    await engine.dispose()


async def test_the_lesson_model_agrees_with_the_migrations(migrated_database) -> None:
    def diff(sync_connection):  # type: ignore[no-untyped-def]
        context = MigrationContext.configure(sync_connection, opts={"compare_type": True})
        return compare_metadata(context, Base.metadata)

    async with migrated_database.connect() as connection:
        differences = await connection.run_sync(diff)

    about_lessons = [d for d in differences if "lessons" in repr(d)]
    assert about_lessons == []


async def test_the_tags_index_is_a_gin_index_in_the_database(migrated_database) -> None:
    async with migrated_database.connect() as connection:
        definition = await connection.scalar(
            text("SELECT indexdef FROM pg_indexes WHERE indexname = 'ix_lessons_tags'")
        )

    assert definition is not None, "migration 0005 should have created it"
    assert "USING gin" in definition
