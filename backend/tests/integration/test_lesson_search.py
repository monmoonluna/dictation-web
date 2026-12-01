"""Integration test for `LessonRepository.search` against a real PostgreSQL.

The in-memory repository filters with Python `in` and `lower()`. Postgres does
it with `@>` on a GIN index and `ILIKE` with an escape character. Those are
different enough that only a real database can confirm the two agree -- and
the LIKE escaping in particular cannot fail anywhere else.

Skipped unless TEST_DATABASE_URL points at a disposable database.
"""

import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.domain.entities.lesson import Lesson
from app.domain.entities.user import User
from app.domain.repositories.lesson_repository import LessonQuery
from app.domain.value_objects.email import Email
from app.domain.value_objects.lesson_level import LessonLevel
from app.domain.value_objects.lesson_visibility import LessonVisibility
from app.infrastructure.database.base import Base
from app.infrastructure.database.models import (  # noqa: F401
    LessonModel,
    SentenceModel,
    UserModel,
    UserSettingsModel,
)
from app.infrastructure.database.repositories.sqlalchemy_lesson_repository import (
    SqlAlchemyLessonRepository,
)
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


@pytest_asyncio.fixture
async def owner_id(session) -> uuid.UUID:
    user = await SqlAlchemyUserRepository(session).save(
        User.register(
            email=Email("owner@example.com"),
            password_hash=Argon2PasswordHasher().hash("password123"),
            full_name="Owner",
        )
    )
    return user.id


async def store(
    session,
    owner_id: uuid.UUID,
    title: str,
    visibility: LessonVisibility = LessonVisibility.PRIVATE,
    level: LessonLevel | None = None,
    tags: list[str] | None = None,
) -> Lesson:
    lesson = Lesson.create(
        owner_id=owner_id,
        title=title,
        source_type="local_file",
        media_path="a.wav",
        language="en",
    )
    lesson.visibility = visibility
    lesson.level = level
    lesson.tags = tags or []
    return await SqlAlchemyLessonRepository(session).save(lesson)


async def test_the_new_columns_round_trip(session, owner_id) -> None:
    repository = SqlAlchemyLessonRepository(session)
    saved = await store(
        session,
        owner_id,
        "Weather",
        LessonVisibility.PENDING_REVIEW,
        LessonLevel.B2,
        ["news", "bbc"],
    )

    found = await repository.find_by_id(saved.id)

    assert found.visibility is LessonVisibility.PENDING_REVIEW
    assert found.level is LessonLevel.B2
    assert found.tags == ["news", "bbc"]


async def test_a_lesson_with_no_tags_reads_back_as_an_empty_list(session, owner_id) -> None:
    """A NULL array would make `len(lesson.tags)` explode in the API layer."""
    saved = await store(session, owner_id, "No tags")

    found = await SqlAlchemyLessonRepository(session).find_by_id(saved.id)

    assert found.tags == []


async def test_total_counts_every_match_not_the_page(session, owner_id) -> None:
    for index in range(5):
        await store(session, owner_id, f"Lesson {index}")

    page = await SqlAlchemyLessonRepository(session).search(
        LessonQuery(owner_id=owner_id, limit=2, offset=1)
    )

    assert page.total == 5
    assert len(page.items) == 2


async def test_the_limit_is_capped_in_the_query_object(session, owner_id) -> None:
    for index in range(3):
        await store(session, owner_id, f"Lesson {index}")

    page = await SqlAlchemyLessonRepository(session).search(
        LessonQuery(owner_id=owner_id, limit=100_000)
    )

    assert page.limit == 100, "LessonQuery must clamp before SQL sees it"


async def test_search_is_case_insensitive(session, owner_id) -> None:
    await store(session, owner_id, "Weather Report")

    page = await SqlAlchemyLessonRepository(session).search(
        LessonQuery(owner_id=owner_id, search="weather")
    )

    assert page.total == 1


async def test_a_percent_in_the_search_is_a_literal(session, owner_id) -> None:
    """Unescaped, `%` would be a wildcard and match every lesson."""
    await store(session, owner_id, "100% effort")
    await store(session, owner_id, "Something else")

    repository = SqlAlchemyLessonRepository(session)

    # A literal % matches only the title that really contains one. As a
    # wildcard it would have matched both.
    literal = await repository.search(LessonQuery(owner_id=owner_id, search="%"))
    assert literal.total == 1
    assert literal.items[0].title == "100% effort"

    assert (await repository.search(LessonQuery(owner_id=owner_id, search="100%"))).total == 1


async def test_an_underscore_in_the_search_is_a_literal(session, owner_id) -> None:
    await store(session, owner_id, "snake_case title")
    await store(session, owner_id, "snakeXcase title")

    page = await SqlAlchemyLessonRepository(session).search(
        LessonQuery(owner_id=owner_id, search="snake_case")
    )

    assert page.total == 1


async def test_several_tags_mean_contains_all_of_them(session, owner_id) -> None:
    await store(session, owner_id, "Both", tags=["news", "bbc"])
    await store(session, owner_id, "One", tags=["news"])

    repository = SqlAlchemyLessonRepository(session)

    assert (await repository.search(LessonQuery(owner_id=owner_id, tags=("news",)))).total == 2
    both = await repository.search(LessonQuery(owner_id=owner_id, tags=("news", "bbc")))
    assert both.total == 1


async def test_filter_by_level_and_visibility(session, owner_id) -> None:
    await store(session, owner_id, "Public B1", LessonVisibility.PUBLIC, LessonLevel.B1)
    await store(session, owner_id, "Private B1", LessonVisibility.PRIVATE, LessonLevel.B1)
    await store(session, owner_id, "Public C1", LessonVisibility.PUBLIC, LessonLevel.C1)

    repository = SqlAlchemyLessonRepository(session)

    public = await repository.search(LessonQuery(visibility=LessonVisibility.PUBLIC))
    assert public.total == 2

    narrowed = await repository.search(
        LessonQuery(visibility=LessonVisibility.PUBLIC, level=LessonLevel.B1)
    )
    assert narrowed.total == 1
    assert narrowed.items[0].title == "Public B1"


async def test_updating_visibility_and_tags_persists(session, owner_id) -> None:
    repository = SqlAlchemyLessonRepository(session)
    saved = await store(session, owner_id, "Weather")

    await repository.update(
        saved.id,
        {"visibility": LessonVisibility.PUBLIC, "tags": ["news"], "level": LessonLevel.A2},
    )

    found = await repository.find_by_id(saved.id)
    assert found.visibility is LessonVisibility.PUBLIC
    assert found.tags == ["news"]
    assert found.level is LessonLevel.A2
