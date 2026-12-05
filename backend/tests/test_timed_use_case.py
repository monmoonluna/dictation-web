"""TimedUseCase: the duck-typed decorator around a use case."""

import logging

import pytest

from app.api.dependencies import admin, auth, jobs, lessons
from app.application.decorators.timed import TimedUseCase, timed
from app.domain.exceptions import InvalidCredentialsError
from app.infrastructure.config.settings import get_settings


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


async def test_the_helper_wraps_and_still_runs_the_use_case(caplog) -> None:
    caplog.set_level(logging.INFO, logger="app.timing")
    inner = FakeUseCase()

    wrapped = timed(inner)

    assert isinstance(wrapped, TimedUseCase)
    assert await wrapped.execute(7) == "done"
    assert inner.calls == [(7,)]
    assert "FakeUseCase took" in caplog.text


PROVIDERS = [
    (auth.get_register_user, (None, None)),
    (auth.get_authenticate_user, (None, None, None)),
    (auth.get_refresh_tokens, (None, None)),
    (auth.get_update_profile, (None,)),
    (auth.get_change_password, (None, None, None)),
    (auth.get_read_settings, (None,)),
    (auth.get_update_settings, (None,)),
    (lessons.get_list_lessons, (None,)),
    (lessons.get_list_public_lessons, (None,)),
    (lessons.get_get_lesson, (None,)),
    (lessons.get_create_lesson, (None,)),
    (lessons.get_update_lesson, (None,)),
    (lessons.get_set_visibility, (None,)),
    (lessons.get_delete_lesson, (None, None, None, None)),
    (lessons.get_upload_lesson, (None, None, None, get_settings())),
    (jobs.get_submit_media_job, (None, None, None, None)),
    (admin.get_list_users, (None,)),
    (admin.get_update_user_access, (None, None)),
    (admin.get_list_lessons_for_admin, (None,)),
    (admin.get_approve_lesson, (None, None)),
    (admin.get_list_audit_log, (None,)),
    (admin.get_list_active_jobs, (None, get_settings())),
]


@pytest.mark.parametrize(
    ("provider", "arguments"), PROVIDERS, ids=lambda p: getattr(p, "__name__", "")
)
def test_the_api_hands_out_timed_use_cases(provider, arguments) -> None:
    """The decorator used to exist without being applied anywhere. This pins
    the wiring, so a provider cannot quietly go back to the bare use case."""
    assert isinstance(provider(*arguments), TimedUseCase)


async def test_a_request_is_timed_under_the_use_case_name(client, caplog) -> None:
    """End to end: a real route, a real provider, one line in `app.timing`."""
    from app.api.dependencies.auth import get_audit_log
    from app.infrastructure.memory.in_memory_audit_log import InMemoryAuditLog

    caplog.set_level(logging.INFO, logger="app.timing")
    client.app.dependency_overrides[auth.get_user_repository] = lambda: _NoUsers()
    client.app.dependency_overrides[get_audit_log] = lambda: InMemoryAuditLog()

    response = client.post(
        "/api/v1/auth/login", json={"email": "nobody@example.com", "password": "password123"}
    )

    assert response.status_code == 401
    assert "AuthenticateUser failed" in caplog.text
    assert "nobody@example.com" not in caplog.text


class _NoUsers:
    async def find_by_email(self, email):
        return None


class RefusingUseCase:
    async def execute(self):
        raise InvalidCredentialsError("Wrong email or password")


async def test_an_expected_refusal_is_logged_at_info_not_warning(caplog) -> None:
    """Every use case is wrapped now. A wrong password is the use case working,
    so it must not look like a fault in the log."""
    caplog.set_level(logging.INFO, logger="app.timing")

    with pytest.raises(InvalidCredentialsError):
        await TimedUseCase(RefusingUseCase()).execute()

    [record] = [r for r in caplog.records if r.name == "app.timing"]
    assert record.levelno == logging.INFO
    assert "RefusingUseCase failed" in record.getMessage()


async def test_an_unexpected_error_is_still_a_warning(caplog) -> None:
    caplog.set_level(logging.INFO, logger="app.timing")

    with pytest.raises(ValueError):
        await TimedUseCase(FailingUseCase()).execute()

    [record] = [r for r in caplog.records if r.name == "app.timing"]
    assert record.levelno == logging.WARNING
