"""Issue #51: every index the lesson migrations create must also be declared on
the model.

No database needed: the migration files are read as text. An index the model
does not know about is a difference `alembic check` reports, and the next
`autogenerate` would emit a `drop_index` for it.
"""

import re
from pathlib import Path

from app.infrastructure.database.models.lesson_model import LessonModel

VERSIONS = Path(__file__).resolve().parent.parent / "alembic" / "versions"

# op.create_index("ix_lessons_tags", "lessons", ...) and the op.f(...) spelling.
CREATE_INDEX = re.compile(
    r"""op\.create_index\(\s*(?:op\.f\(\s*)?["'](?P<name>\w+)["']\)?\s*,\s*["'](?P<table>\w+)["']""",
)


def indexes_created_for(table: str) -> set[str]:
    return {
        match.group("name")
        for path in VERSIONS.glob("*.py")
        for match in CREATE_INDEX.finditer(path.read_text(encoding="utf-8"))
        if match.group("table") == table
    }


def test_the_model_declares_the_gin_index_on_tags() -> None:
    tags_index = next(
        index for index in LessonModel.__table__.indexes if index.name == "ix_lessons_tags"
    )

    assert [column.name for column in tags_index.columns] == ["tags"]
    assert tags_index.dialect_options["postgresql"]["using"] == "gin"


def test_the_model_declares_every_index_the_migrations_create() -> None:
    declared = {index.name for index in LessonModel.__table__.indexes}

    assert indexes_created_for("lessons") <= declared
