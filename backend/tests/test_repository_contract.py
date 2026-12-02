"""The in-memory adapters must behave like the SQL ones.

A FakeRepository only earns its place if a test that passes against it would
also pass against PostgreSQL. `save()` broke that: the in-memory versions
overwrote an existing id while the SQLAlchemy versions use `session.add` and
raise. C spotted it while building the job worker.

The matching SQL-side assertions live in
`tests/integration/test_sqlalchemy_lesson_repository.py`, because only a real
session raises `IntegrityError`.
"""

import uuid

import pytest

from app.domain.entities.lesson import Lesson
from app.domain.entities.user import User
from app.domain.value_objects.email import Email
from app.domain.value_objects.password_hash import PasswordHash
from app.infrastructure.memory.in_memory_lesson_repository import InMemoryLessonRepository
from app.infrastructure.memory.in_memory_user_repository import InMemoryUserRepository

HASH = PasswordHash("$argon2id$v=19$m=65536,t=3,p=4$" + "x" * 60)


def a_lesson(title: str = "Weather report") -> Lesson:
    return Lesson.create(
        owner_id=uuid.uuid4(),
        title=title,
        source_type="local_file",
        media_path="a.wav",
        language="en",
    )


def a_user(email: str = "someone@example.com") -> User:
    return User.register(email=Email(email), password_hash=HASH, full_name="Someone")


# --- save() is insert-only --------------------------------------------------


async def test_saving_a_lesson_twice_is_refused() -> None:
    repository = InMemoryLessonRepository()
    lesson = await repository.save(a_lesson())

    with pytest.raises(ValueError):
        await repository.save(lesson)


async def test_saving_a_user_twice_is_refused() -> None:
    repository = InMemoryUserRepository()
    user = await repository.save(a_user())

    with pytest.raises(ValueError):
        await repository.save(user)


async def test_a_refused_save_changes_nothing() -> None:
    """The first lesson must survive the rejected second save."""
    repository = InMemoryLessonRepository()
    saved = await repository.save(a_lesson("Original"))

    clash = a_lesson("Overwrite")
    clash.id = saved.id
    with pytest.raises(ValueError):
        await repository.save(clash)

    assert (await repository.find_by_id(saved.id)).title == "Original"


async def test_update_is_how_you_change_an_existing_lesson() -> None:
    repository = InMemoryLessonRepository()
    saved = await repository.save(a_lesson("Original"))

    updated = await repository.update(saved.id, {"title": "Renamed"})

    assert updated.title == "Renamed"


# --- the stored entity is a copy, not the caller's object ------------------


async def test_mutating_the_argument_does_not_change_stored_state() -> None:
    """SQLAlchemy hands back rows, not the caller's object; in-memory copies
    so the two cannot diverge."""
    repository = InMemoryLessonRepository()
    lesson = a_lesson("Original")
    saved = await repository.save(lesson)

    lesson.title = "Mutated behind the repository's back"

    assert (await repository.find_by_id(saved.id)).title == "Original"


async def test_mutating_the_result_does_not_change_stored_state() -> None:
    repository = InMemoryLessonRepository()
    saved = await repository.save(a_lesson("Original"))

    saved.title = "Mutated"

    assert (await repository.find_by_id(saved.id)).title == "Original"
