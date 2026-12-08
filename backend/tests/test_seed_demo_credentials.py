"""The demo seed defaults must survive the auth schemas (no database needed).

PR review of task 9.4 found `admin@demo.local` rejected by `POST /auth/login`
with a 422: `EmailStr` runs `email-validator`, which refuses special-use
suffixes such as `.local`, `.test`, `.localhost` and `.invalid`. The seeded
hash was fine, but nobody could ever reach the password check. This test fails
fast if a future default picks one of those suffixes again; it needs no
PostgreSQL, so it runs on every CI job rather than only the integration one.
"""

import pytest

from app.api.schemas.auth import LoginRequest, RegisterRequest
from scripts.seed_demo_data import (
    DEFAULT_ADMIN_EMAIL,
    DEFAULT_ADMIN_PASSWORD,
    DEFAULT_LEARNER_EMAIL,
    DEFAULT_LEARNER_PASSWORD,
)

DEFAULT_CREDENTIALS = [
    pytest.param(DEFAULT_ADMIN_EMAIL, DEFAULT_ADMIN_PASSWORD, id="admin"),
    pytest.param(DEFAULT_LEARNER_EMAIL, DEFAULT_LEARNER_PASSWORD, id="learner"),
]


@pytest.mark.parametrize(("email", "password"), DEFAULT_CREDENTIALS)
def test_default_credentials_pass_the_login_schema(email: str, password: str) -> None:
    request = LoginRequest(email=email, password=password)

    assert request.email == email


@pytest.mark.parametrize(("email", "password"), DEFAULT_CREDENTIALS)
def test_default_credentials_pass_the_register_schema(email: str, password: str) -> None:
    """Register is stricter (minimum password length), so check it too."""
    request = RegisterRequest(email=email, password=password)

    assert request.email == email


# The suffixes RFC 2606 and RFC 6761 reserve for documentation and local use.
# `email-validator` refuses the local-use ones; `example.com` is the one that is
# both reserved for documentation and a routable-looking domain it accepts.
SPECIAL_USE_SUFFIXES = (".local", ".test", ".localhost", ".invalid", ".example")


@pytest.mark.parametrize(("email", "password"), DEFAULT_CREDENTIALS)
def test_defaults_avoid_special_use_suffixes(email: str, password: str) -> None:
    """The check above is the real guard; this one names the trap it fell into.

    Asserting on `email-validator`'s own reserved list would go red whenever the
    library changed that list, even with our defaults still working, so this
    looks only at our own constants.
    """
    _, _, domain = email.rpartition("@")

    assert domain, f"{email!r} has no domain part"
    offenders = [suffix for suffix in SPECIAL_USE_SUFFIXES if domain.endswith(suffix)]
    assert not offenders, (
        f"{email!r} uses the special-use suffix {offenders[0]!r}; `EmailStr` rejects "
        "those with a 422 before the password is checked, so the account cannot log in"
    )
