"""Every domain error must be given a status on purpose.

`STATUS_BY_ERROR.get(type(exc), 400)` means a new error class silently answers
400. That has now happened three times: `ForbiddenError` (added week 4, found
week 6), `LessonNotFoundError` (added week 5, found week 6), and
`InvalidJobError` / `InvalidJobTransitionError` (merged in PR #15, found while
reviewing PR #23).

So the rule is mechanical from here: add an error, add it to STATUS_BY_ERROR or
to DELIBERATELY_DEFAULT below, with a reason.
"""

import inspect

import pytest

from app.api.middleware.error_handlers import STATUS_BY_ERROR
from app.domain import exceptions as domain_exceptions
from app.domain.exceptions import DomainError

# Errors that genuinely mean "bad request" and need no entry of their own.
DELIBERATELY_DEFAULT = {
    "DomainError",  # the base class, never raised directly
    "InvalidPasswordHashError",  # only raised on a malformed stored hash: a bug, 500-ish
    "InvalidSettingsError",  # bad settings payload
    "TranscriptionFailedError",  # recorded on the job, never returned to a caller
}


def all_domain_errors() -> list[type[DomainError]]:
    return [
        obj
        for _, obj in inspect.getmembers(domain_exceptions, inspect.isclass)
        if issubclass(obj, DomainError)
    ]


def test_there_are_domain_errors_to_check() -> None:
    assert len(all_domain_errors()) > 5


@pytest.mark.parametrize("error", all_domain_errors(), ids=lambda e: e.__name__)
def test_every_domain_error_has_a_decided_status(error: type[DomainError]) -> None:
    assert error in STATUS_BY_ERROR or error.__name__ in DELIBERATELY_DEFAULT, (
        f"{error.__name__} is not in STATUS_BY_ERROR, so it answers 400 by "
        f"accident. Give it a status, or list it in DELIBERATELY_DEFAULT with a "
        f"reason."
    )


@pytest.mark.parametrize("error", all_domain_errors(), ids=lambda e: e.__name__)
def test_every_domain_error_has_its_own_code(error: type[DomainError]) -> None:
    """Clients branch on `code`, so two errors sharing one code is a bug."""
    if error is DomainError:
        return

    assert error.code != DomainError.code, f"{error.__name__} never set its own code"


def test_no_two_errors_share_a_code() -> None:
    codes: dict[str, str] = {}
    for error in all_domain_errors():
        if error is DomainError:
            continue
        clash = codes.get(error.code)
        assert clash is None, f"{error.__name__} and {clash} both use code {error.code}"
        codes[error.code] = error.__name__
