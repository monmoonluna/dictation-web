"""Contract tests for StatsRepository port and InMemoryStatsRepository."""

import inspect
from abc import ABC

from app.domain.ports import StatsRepository


def test_stats_repository_port_is_abstract_and_async() -> None:
    assert issubclass(StatsRepository, ABC)
    assert StatsRepository.__abstractmethods__
    for name in StatsRepository.__abstractmethods__:
        assert inspect.iscoroutinefunction(getattr(StatsRepository, name))
