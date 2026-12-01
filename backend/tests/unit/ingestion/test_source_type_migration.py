"""Offline Alembic drift test for the lessons.source_type CHECK constraint."""

from __future__ import annotations

import contextlib
import io
import re

from alembic.config import Config

from alembic import command
from app.domain.value_objects.source_type import SourceType


def test_head_migration_check_matches_source_type_enum() -> None:
    """The constraint installed by the migration chain must list every enum value."""
    buffer = io.StringIO()
    config = Config("alembic.ini", stdout=buffer)
    with contextlib.redirect_stdout(buffer):
        command.upgrade(config, "base:head", sql=True)

    sql = buffer.getvalue()
    marker = "ck_lessons_source_type"
    start = sql.rindex(marker)
    statement = sql[start : sql.index(";", start)]

    installed = set(re.findall(r"'([^']+)'", statement))
    assert installed == {member.value for member in SourceType}
