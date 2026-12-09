"""The demo seed's credentials must actually work (no database needed).

PR review of task 9.4 found `admin@demo.local` rejected by `POST /auth/login`
with a 422: `EmailStr` runs `email-validator`, which refuses special-use
suffixes such as `.local`, `.test`, `.localhost` and `.invalid`. The seeded
hash was fine, but nobody could ever reach the password check. This test fails
fast if a future default picks one of those suffixes again; it needs no
PostgreSQL, so it runs on every CI job rather than only the integration one.
"""

import pytest

from app.api.schemas.auth import LoginRequest, RegisterRequest
from app.infrastructure.security.password_hasher import Argon2PasswordHasher
from scripts.seed_demo_data import (
    DEFAULT_ADMIN_EMAIL,
    DEFAULT_ADMIN_PASSWORD,
    DEFAULT_LEARNER_EMAIL,
    DEFAULT_LEARNER_PASSWORD,
    _password_matches,
)

# What `seed_dev_user.py` puts in `hashed_password`: not a hash at all.
DEV_USER_PLACEHOLDER = "dev-placeholder-not-for-login"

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


def test_password_check_reads_a_matching_hash() -> None:
    stored = Argon2PasswordHasher().hash(DEFAULT_ADMIN_PASSWORD).value

    assert _password_matches(DEFAULT_ADMIN_PASSWORD, stored) is True


def test_password_check_reads_a_different_password() -> None:
    stored = Argon2PasswordHasher().hash("SomethingElse123!").value

    assert _password_matches(DEFAULT_ADMIN_PASSWORD, stored) is False


@pytest.mark.parametrize(
    "unusable_hash",
    [
        pytest.param(DEV_USER_PLACEHOLDER, id="seed_dev_user_placeholder"),
        pytest.param("", id="empty"),
        pytest.param("plaintext", id="no_modular_crypt_prefix"),
        pytest.param("$argon2id$v=19$m=1,t=1,p=1$aaaa$bbbb", id="prefixed_but_malformed"),
    ],
)
def test_password_check_reports_an_unusable_hash_instead_of_raising(unusable_hash: str) -> None:
    """A row that cannot authenticate is a warning, not a traceback.

    `PasswordHash` raises `InvalidPasswordHashError` on anything without a
    modular-crypt prefix, and the hasher raises `VerificationError` on a
    prefixed-but-malformed digest. A user left behind by `seed_dev_user.py`
    carries the first kind, so seeding over it used to crash.
    """
    assert _password_matches(DEFAULT_ADMIN_PASSWORD, unusable_hash) is None
