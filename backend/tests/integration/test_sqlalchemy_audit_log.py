"""Integration test: the audit log against a real PostgreSQL.

Skipped unless TEST_DATABASE_URL points at a disposable database.
"""

import os
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import inspect
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.domain.entities.audit_entry import AuditEntry
from app.domain.value_objects.audit_action import AuditAction
from app.infrastructure.database import models  # noqa: F401  (registers every model)
from app.infrastructure.database.base import Base
from app.infrastructure.database.repositories.sqlalchemy_audit_log import SqlAlchemyAuditLog

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set"),
]


@pytest_asyncio.fixture
async def engine():
    engine = create_async_engine(TEST_DATABASE_URL, poolclass=None)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def session(engine):
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with factory() as open_session:
        yield open_session


def an_entry(action: AuditAction = AuditAction.LESSON_APPROVED, minutes: int = 0) -> AuditEntry:
    return AuditEntry(
        id=uuid.uuid4(),
        occurred_at=datetime(2026, 12, 4, tzinfo=UTC) + timedelta(minutes=minutes),
        action=action,
        actor_id=uuid.uuid4(),
        actor_email="admin@example.com",
        target_type=action.value.split(".")[0],
        target_id=uuid.uuid4(),
        target_label=f"entry {minutes}",
        details={"is_active": {"from": True, "to": False}},
    )


async def test_an_entry_round_trips_every_field(session) -> None:
    log = SqlAlchemyAuditLog(session, request_id="req-1")
    entry = an_entry()

    await log.record(entry)
    await session.commit()
    [found] = (await log.list_page(10, 0)).items

    assert found == replace(entry, request_id="req-1")


async def test_an_entry_about_a_target_that_never_existed_is_accepted(session) -> None:
    """No foreign keys: the ids above belong to no user and no lesson, and
    the row is stored all the same. That is what lets an entry outlive its
    target."""
    await SqlAlchemyAuditLog(session).record(an_entry())
    await session.commit()

    assert (await SqlAlchemyAuditLog(session).list_page(10, 0)).total == 1


async def test_old_login_failures_are_pruned_without_deleting_other_audit_events(session) -> None:
    old_failure = replace(
        an_entry(AuditAction.AUTH_LOGIN_FAILED),
        occurred_at=datetime.now(UTC) - timedelta(days=91),
    )
    old_approval = replace(
        an_entry(AuditAction.LESSON_APPROVED),
        occurred_at=datetime.now(UTC) - timedelta(days=91),
    )
    log = SqlAlchemyAuditLog(session)
    await log.record(old_failure)
    await log.record(old_approval)
    await log.record(an_entry(AuditAction.AUTH_LOGIN_FAILED))
    await session.commit()

    failures = await log.list_page(10, 0, AuditAction.AUTH_LOGIN_FAILED)
    approvals = await log.list_page(10, 0, AuditAction.LESSON_APPROVED)

    assert failures.total == 1
    assert approvals.total == 1
    assert approvals.items[0].id == old_approval.id


async def test_the_table_has_no_foreign_key(engine) -> None:
    async with engine.connect() as connection:
        keys = await connection.run_sync(lambda sync: inspect(sync).get_foreign_keys("audit_logs"))

    assert keys == []


async def test_pages_are_newest_first_and_the_filter_applies_to_the_total(session) -> None:
    log = SqlAlchemyAuditLog(session)
    for minutes, action in enumerate(
        [AuditAction.LESSON_APPROVED, AuditAction.USER_ACCESS_CHANGED, AuditAction.LESSON_APPROVED]
    ):
        await log.record(an_entry(action, minutes))
    await session.commit()

    everything = await log.list_page(limit=2, offset=0)
    approvals = await log.list_page(limit=10, offset=0, action=AuditAction.LESSON_APPROVED)

    assert [e.target_label for e in everything.items] == ["entry 2", "entry 1"]
    assert everything.total == 3
    assert [e.target_label for e in approvals.items] == ["entry 2", "entry 0"]
    assert approvals.total == 2


async def test_an_entry_is_rolled_back_with_the_change_it_describes(session) -> None:
    await SqlAlchemyAuditLog(session).record(an_entry())
    await session.rollback()

    assert (await SqlAlchemyAuditLog(session).list_page(10, 0)).total == 0


async def test_an_overlong_request_id_is_cut_to_fit_the_column(session) -> None:
    log = SqlAlchemyAuditLog(session, request_id="r" * 500)

    await log.record(an_entry())
    await session.commit()
    [found] = (await log.list_page(10, 0)).items

    assert found.request_id == "r" * 64
