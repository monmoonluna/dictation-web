"""TimedUseCase: the duck-typed decorator around a use case."""

import logging

import pytest

from app.application.decorators.timed import TimedUseCase


class FakeUseCase:
    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.label = "profile"

    async def execute(self, *args):
        self.calls.append(args)
        return "done"


class FailingUseCase:
    async def execute(self):
        raise ValueError("secret-token-abc123 is invalid")


async def test_it_forwards_arguments_and_the_result() -> None:
    inner = FakeUseCase()
    timed = TimedUseCase(inner)

    result = await timed.execute(1, 2)

    assert result == "done"
    assert inner.calls == [(1, 2)]


async def test_it_logs_how_long_the_use_case_took(caplog) -> None:
    caplog.set_level(logging.INFO, logger="app.timing")

    await TimedUseCase(FakeUseCase(), name="RegisterUser").execute()

    assert "RegisterUser took" in caplog.text


async def test_the_name_defaults_to_the_wrapped_class(caplog) -> None:
    caplog.set_level(logging.INFO, logger="app.timing")

    await TimedUseCase(FakeUseCase()).execute()

    assert "FakeUseCase" in caplog.text


async def test_a_failure_still_propagates(caplog) -> None:
    caplog.set_level(logging.WARNING, logger="app.timing")

    with pytest.raises(ValueError):
        await TimedUseCase(FailingUseCase()).execute()

    assert "FailingUseCase failed" in caplog.text


async def test_the_log_line_does_not_repeat_the_error_message(caplog) -> None:
    """An exception message can carry an email or a token, so only the
    exception class is logged."""
    caplog.set_level(logging.WARNING, logger="app.timing")

    with pytest.raises(ValueError):
        await TimedUseCase(FailingUseCase()).execute()

    assert "secret-token-abc123" not in caplog.text
    assert "ValueError" in caplog.text


def test_other_attributes_are_forwarded() -> None:
    """The wrapper must stay a drop-in replacement."""
    assert TimedUseCase(FakeUseCase()).label == "profile"
