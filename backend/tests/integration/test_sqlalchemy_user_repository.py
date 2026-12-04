"""Integration test: the SQLAlchemy mapping against a real PostgreSQL.

Skipped unless TEST_DATABASE_URL points at a disposable database.
"""

import asyncio
import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.domain.entities.user import User
from app.domain.value_objects.email import Email
from app.domain.value_objects.role import Role
from app.infrastructure.database.base import Base
from app.infrastructure.database.models import UserModel, UserSettingsModel  # noqa: F401
from app.infrastructure.database.repositories.sqlalchemy_user_repository import (
    SqlAlchemyUserRepository,
)
from app.infrastructure.security.password_hasher import Argon2PasswordHasher

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set"),
]


@pytest_asyncio.fixture
async def session():
    engine = create_async_engine(TEST_DATABASE_URL, poolclass=None)

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with factory() as open_session:
        yield open_session

    await engine.dispose()


def make_user(email: str = "stored@example.com", role: Role = Role.USER) -> User:
    return User.register(
        email=Email(email),
        password_hash=Argon2PasswordHasher().hash("password123"),
        full_name="Stored User",
        role=role,
    )


async def test_save_then_find_by_id_round_trips_every_field(session) -> None:
    repository = SqlAlchemyUserRepository(session)
    saved = await repository.save(make_user(role=Role.ADMIN))

    found = await repository.find_by_id(saved.id)

    assert found is not None
    assert found.email == saved.email
    assert found.full_name == "Stored User"
    assert found.role is Role.ADMIN
    assert found.is_active is True


async def test_find_by_email_is_case_insensitive_through_the_value_object(session) -> None:
    repository = SqlAlchemyUserRepository(session)
    await repository.save(make_user("Mixed.Case@Example.COM"))

    found = await repository.find_by_email(Email("mixed.case@example.com"))

    assert found is not None


async def test_exists_by_email(session) -> None:
    repository = SqlAlchemyUserRepository(session)
    await repository.save(make_user())

    assert await repository.exists_by_email(Email("stored@example.com"))
    assert not await repository.exists_by_email(Email("nobody@example.com"))


async def test_update_persists_changes(session) -> None:
    repository = SqlAlchemyUserRepository(session)
    saved = await repository.save(make_user())

    updated = await repository.update(saved.id, {"full_name": "Renamed"})

    assert updated.full_name == "Renamed"
    assert (await repository.find_by_id(saved.id)).full_name == "Renamed"


async def test_delete_is_idempotent(session) -> None:
    repository = SqlAlchemyUserRepository(session)
    saved = await repository.save(make_user())

    await repository.delete(saved.id)
    await repository.delete(saved.id)
    await repository.delete(uuid.uuid4())

    assert await repository.find_by_id(saved.id) is None


async def test_find_all_returns_saved_users(session) -> None:
    repository = SqlAlchemyUserRepository(session)
    await repository.save(make_user("one@example.com"))
    await repository.save(make_user("two@example.com"))

    assert len(await repository.find_all()) == 2


async def test_list_page_is_oldest_first_and_total_ignores_the_page(session) -> None:
    """Backs GET /admin/users: the order must be stable from page to page."""
    repository = SqlAlchemyUserRepository(session)
    for name in ("first", "second", "third"):
        await repository.save(make_user(f"{name}@example.com"))
        # `created_at` is the transaction's start time in PostgreSQL, so three
        # inserts in one transaction would tie and fall back to the random id.
        await session.commit()

    page = await repository.list_page(limit=2, offset=1)

    assert [user.email.value for user in page.items] == ["second@example.com", "third@example.com"]
    assert (page.total, page.limit, page.offset) == (3, 2, 1)


async def test_list_page_of_an_empty_table_is_empty_not_an_error(session) -> None:
    page = await SqlAlchemyUserRepository(session).list_page(limit=20, offset=0)

    assert (page.items, page.total) == ([], 0)


async def test_lock_active_admins_returns_only_admins_that_are_active(session) -> None:
    repository = SqlAlchemyUserRepository(session)
    admin = await repository.save(make_user("admin@example.com", role=Role.ADMIN))
    locked = await repository.save(make_user("locked@example.com", role=Role.ADMIN))
    await repository.update(locked.id, {"is_active": False})
    await repository.save(make_user("plain@example.com"))

    assert await repository.lock_active_admins() == [admin.id]


async def test_a_waiting_caller_does_not_see_an_admin_the_first_one_demoted() -> None:
    """The race the lock exists for: A demotes B while B demotes A. The second
    transaction must wait, and then find B gone from the list."""
    engine = create_async_engine(TEST_DATABASE_URL)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with factory() as setup, setup.begin():
        repository = SqlAlchemyUserRepository(setup)
        a = await repository.save(make_user("a@example.com", role=Role.ADMIN))
        b = await repository.save(make_user("b@example.com", role=Role.ADMIN))

    async with factory() as first, factory() as second:
        await first.begin()
        assert set(await SqlAlchemyUserRepository(first).lock_active_admins()) == {a.id, b.id}

        waiting = asyncio.create_task(SqlAlchemyUserRepository(second).lock_active_admins())
        await asyncio.sleep(0.3)
        assert not waiting.done(), "the second caller must wait for the lock"

        await SqlAlchemyUserRepository(first).update(b.id, {"role": Role.USER})
        await first.commit()

        assert await asyncio.wait_for(waiting, timeout=5) == [a.id]
        await second.rollback()

    await engine.dispose()
