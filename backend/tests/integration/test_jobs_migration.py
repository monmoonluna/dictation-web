"""Integration test: migration 0004 (the `jobs` table) against a real PostgreSQL.

The other integration tests build tables with `Base.metadata.create_all`, which
never runs a migration. Here the real `alembic upgrade head` runs on an empty
schema, so a mistake in the migration file itself (wrong index, missing
CASCADE, a model that disagrees with the table) shows up.

Skipped unless TEST_DATABASE_URL points at a disposable database: the test
drops and recreates the `public` schema.
"""

import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
import pytest_asyncio
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.infrastructure.database import models  # noqa: F401  (registers every model)
from app.infrastructure.database.base import Base

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")
BACKEND = Path(__file__).resolve().parents[2]

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set"),
]


def alembic(*args: str) -> None:
    """Run the real Alembic CLI, as a developer or CI would, against the test DB."""
    subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND,
        env={**os.environ, "DATABASE_URL": TEST_DATABASE_URL or ""},
        check=True,
        capture_output=True,
    )


@pytest_asyncio.fixture
async def engine():
    engine = create_async_engine(TEST_DATABASE_URL)
    async with engine.begin() as connection:
        await connection.execute(text("DROP SCHEMA public CASCADE"))
        await connection.execute(text("CREATE SCHEMA public"))
    alembic("upgrade", "head")
    yield engine
    async with engine.begin() as connection:
        await connection.execute(text("DROP SCHEMA public CASCADE"))
        await connection.execute(text("CREATE SCHEMA public"))
    await engine.dispose()


async def a_lesson(engine: AsyncEngine) -> uuid.UUID:
    user_id, lesson_id = uuid.uuid4(), uuid.uuid4()
    async with engine.begin() as connection:
        await connection.execute(
            text("INSERT INTO users (id, email, hashed_password) VALUES (:id, :email, 'x')"),
            {"id": user_id, "email": f"{user_id}@example.com"},
        )
        await connection.execute(
            text(
                "INSERT INTO lessons (id, owner_id, title, source_type, media_path, language) "
                "VALUES (:id, :owner, 't', 'local_file', 'a.wav', 'en')"
            ),
            {"id": lesson_id, "owner": user_id},
        )
    return lesson_id


async def a_job(engine: AsyncEngine, lesson_id: uuid.UUID, status: str = "PENDING") -> None:
    async with engine.begin() as connection:
        owner = await connection.scalar(
            text("SELECT owner_id FROM lessons WHERE id = :id"), {"id": lesson_id}
        )
        await connection.execute(
            text(
                "INSERT INTO jobs (id, lesson_id, owner_id, status, attempt, max_attempts, "
                "cancel_requested, version, created_at, updated_at) VALUES "
                "(:id, :lesson, :owner, :status, 1, 3, false, 1, now(), now())"
            ),
            {"id": uuid.uuid4(), "lesson": lesson_id, "owner": owner, "status": status},
        )


async def test_a_lesson_cannot_have_two_running_jobs(engine: AsyncEngine) -> None:
    lesson = await a_lesson(engine)
    await a_job(engine, lesson, "PENDING")

    with pytest.raises(IntegrityError, match="uq_jobs_one_running_per_lesson"):
        await a_job(engine, lesson, "TRANSCRIBING")


@pytest.mark.parametrize("finished", ["DONE", "FAILED", "CANCELLED"])
async def test_finished_jobs_do_not_block_a_new_one(engine: AsyncEngine, finished: str) -> None:
    lesson = await a_lesson(engine)
    await a_job(engine, lesson, finished)
    await a_job(engine, lesson, finished)  # several finished jobs are fine too

    await a_job(engine, lesson, "PENDING")  # and a new running one is allowed


async def test_a_new_status_counts_as_running_by_default(engine: AsyncEngine) -> None:
    # The index is written as NOT IN (finished statuses), as agreed with A: a status
    # added later is treated as running, so the one-running-job rule keeps holding.
    lesson = await a_lesson(engine)
    await a_job(engine, lesson, "ALIGNING")

    with pytest.raises(IntegrityError):
        await a_job(engine, lesson, "PENDING")


async def test_deleting_a_lesson_deletes_its_jobs(engine: AsyncEngine) -> None:
    lesson = await a_lesson(engine)
    await a_job(engine, lesson)

    async with engine.begin() as connection:
        await connection.execute(text("DELETE FROM lessons WHERE id = :id"), {"id": lesson})
        left = await connection.scalar(text("SELECT count(*) FROM jobs"))

    assert left == 0


async def test_the_model_agrees_with_the_migration(engine: AsyncEngine) -> None:
    # Alembic's own autogenerate diff, limited to the jobs table: empty means the
    # JobModel the code uses describes exactly the table the migration creates.
    def diff(sync_connection):  # type: ignore[no-untyped-def]
        context = MigrationContext.configure(sync_connection, opts={"compare_type": True})
        return compare_metadata(context, Base.metadata)

    async with engine.connect() as connection:
        differences = await connection.run_sync(diff)

    about_jobs = [d for d in differences if "jobs" in repr(d)]
    assert about_jobs == []


async def test_downgrade_removes_the_table_and_upgrade_restores_it(engine: AsyncEngine) -> None:
    alembic("downgrade", "0005_lesson_visibility")
    async with engine.connect() as connection:
        gone = await connection.scalar(text("SELECT to_regclass('public.jobs')"))
    assert gone is None

    alembic("upgrade", "head")
    async with engine.connect() as connection:
        back = await connection.scalar(text("SELECT to_regclass('public.jobs')"))
    assert back == "jobs"
