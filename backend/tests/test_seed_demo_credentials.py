"""The demo seed defaults must survive the auth schemas (no database needed).

PR review of task 9.4 found `admin@demo.local` rejected by `POST /auth/login`
with a 422: `EmailStr` runs `email-validator`, which refuses special-use
suffixes such as `.local`, `.test`, `.localhost` and `.invalid`. The seeded
hash was fine, but nobody could ever reach the password check. This test fails
fast if a future default picks one of those suffixes again; it needs no
PostgreSQL, so it runs on every CI job rather than only the integration one.
"""

import pytest
from pydantic import ValidationError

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


@pytest.mark.parametrize(
    "reserved_email",
    ["admin@demo.local", "admin@demo.test", "admin@demo.localhost", "admin@demo.invalid"],
)
def test_reserved_suffixes_are_what_broke_the_old_defaults(reserved_email: str) -> None:
    """Pins the reason the defaults moved to `example.com`."""
    with pytest.raises(ValidationError):
        LoginRequest(email=reserved_email, password="DemoAdmin123!")
