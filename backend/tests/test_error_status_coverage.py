"""Every domain error must be given a status on purpose.

`STATUS_BY_ERROR.get(type(exc), 400)` means a new error class silently answers
400. That has now happened three times: `ForbiddenError` (added week 4, found
week 6), `LessonNotFoundError` (added week 5, found week 6), and
`InvalidJobError` / `InvalidJobTransitionError` (merged in PR #15, found while
reviewing PR #23).

So the rule is mechanical from here: add an error, add it to STATUS_BY_ERROR or
to DELIBERATELY_DEFAULT below, with a reason.
"""

import importlib
import inspect
import pkgutil

import pytest

from app.api.middleware.error_handlers import STATUS_BY_ERROR
from app.domain import exceptions as domain_exceptions
from app.domain.exceptions import DomainError

# Errors that genuinely mean "bad request" and need no entry of their own.
DELIBERATELY_DEFAULT = {
    "DomainError",  # the base class, never raised directly
    "PracticeError",  # base class for practice errors, never raised directly
    "InvalidPasswordHashError",  # only raised on a malformed stored hash: a bug, 500-ish
    "InvalidSettingsError",  # bad settings payload
    "TranscriptionFailedError",  # recorded on the job, never returned to a caller
    "MediaPreparationError",  # same (C, wave 3): recorded on the job by the worker
}


def all_domain_errors() -> list[type[DomainError]]:
    """Every DomainError subclass in the exceptions package.

    Walks the package's modules rather than reading its namespace. Reading the
    namespace only finds what `__init__.py` re-exports, which made this guard
    useless for exactly the case it exists for: a teammate adds
    `exceptions/practice_errors.py` with eleven error classes, re-exports none
    of them, maps four, and the guard still passes while the other seven answer
    400 by accident.
    """
    found: dict[str, type[DomainError]] = {}

    def collect(module: object) -> None:
        for _, obj in inspect.getmembers(module, inspect.isclass):
            if not issubclass(obj, DomainError):
                continue
            # Keep ours only: a module may import an exception from elsewhere.
            if not obj.__module__.startswith(domain_exceptions.__name__):
                continue
            found[f"{obj.__module__}.{obj.__qualname__}"] = obj

    for info in pkgutil.walk_packages(
        domain_exceptions.__path__, prefix=f"{domain_exceptions.__name__}."
    ):
        collect(importlib.import_module(info.name))

    # The package itself, in case __init__ defines an error of its own.
    collect(domain_exceptions)

    return sorted(found.values(), key=lambda error: error.__name__)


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


def test_the_walker_reaches_modules_the_package_does_not_re_export() -> None:
    """The regression guard for this guard.

    If `all_domain_errors` ever goes back to reading the package namespace,
    this fails: `errors` is reachable only by walking the modules, and any
    future `practice_errors` / `ingestion` module is reachable the same way.
    """
    modules = {error.__module__ for error in all_domain_errors()}

    assert f"{domain_exceptions.__name__}.errors" in modules, (
        "all_domain_errors must find errors by module, not by what __init__ "
        "re-exports, or an error in an unexported module answers 400 unnoticed"
    )
