"""Unit tests for StatsFilterBuilder."""

from datetime import date
from uuid import uuid4

import pytest

from app.domain.exceptions.practice_errors import InvalidStatsFilterError
from app.domain.services.stats_filter_builder import StatsFilterBuilder
from app.domain.value_objects.word_diff import WordOp


def test_stats_filter_builder_valid_build_and_reset() -> None:
    uid = uuid4()
    lid = uuid4()
    built = (
        StatsFilterBuilder()
        .for_user(uid)
        .between(date(2026, 11, 1), date(2026, 11, 28))
        .for_lesson(lid)
        .error_type("wrong")
        .limit(10)
        .build()
    )

    assert built.user_id == uid
    assert built.date_from == date(2026, 11, 1)
    assert built.date_to == date(2026, 11, 28)
    assert built.lesson_id == lid
    assert built.error_type == WordOp.WRONG
    assert built.limit == 10

    uid2 = uuid4()
    second = StatsFilterBuilder().for_user(uid2).build()
    assert second.limit == 20
    assert second.error_type is None


def test_stats_filter_builder_validation_errors() -> None:
    with pytest.raises(InvalidStatsFilterError):
        StatsFilterBuilder().build()

    with pytest.raises(InvalidStatsFilterError):
        (
            StatsFilterBuilder()
            .for_user(uuid4())
            .between(date(2026, 11, 10), date(2026, 11, 1))
            .build()
        )

    with pytest.raises(InvalidStatsFilterError):
        StatsFilterBuilder().for_user(uuid4()).limit(0).build()

    with pytest.raises(InvalidStatsFilterError):
        StatsFilterBuilder().for_user(uuid4()).limit(101).build()

    with pytest.raises(InvalidStatsFilterError):
        StatsFilterBuilder().for_user(uuid4()).error_type("correct")
