"""Issue #48: login must not leak which emails exist, and production must not
start on the placeholder secret key.

The timing test counts hash verifications rather than milliseconds: a wall-clock
assertion is what makes a suite flaky on a shared runner, while the cause of the
30 ms / 3 ms gap measured on the issue is exactly the skipped verify.
"""

import pytest

from app.application.use_cases.authenticate_user import AuthenticateUser
from app.application.use_cases.register_user import RegisterUser, RegisterUserCommand
from app.domain.exceptions import InvalidCredentialsError
from app.domain.ports.password_hasher import PasswordHasher
from app.domain.value_objects.password_hash import PasswordHash
from app.infrastructure.config.settings import (
    DEFAULT_SECRET_KEY,
    MIN_SECRET_KEY_LENGTH,
    PLACEHOLDER_SECRET_PREFIX,
    Settings,
)
from app.infrastructure.memory.in_memory_user_repository import InMemoryUserRepository
from app.infrastructure.security.jwt_service import JWTService
from app.infrastructure.security.password_hasher import Argon2PasswordHasher

DATABASE_URL = "postgresql+asyncpg://test:test@localhost/test"
REAL_SECRET = "unit-test-secret-at-least-32-bytes-long"


class CountingHasher(PasswordHasher):
    """Wraps the real hasher and records every verification it is asked for."""

    def __init__(self) -> None:
        self._inner = Argon2PasswordHasher()
        self.verified: list[PasswordHash] = []

    def hash(self, plain_password: str) -> PasswordHash:
        return self._inner.hash(plain_password)

    def verify(self, plain_password: str, password_hash: PasswordHash) -> bool:
        self.verified.append(password_hash)
        return self._inner.verify(plain_password, password_hash)

    def dummy_hash(self) -> PasswordHash:
        return self._inner.dummy_hash()


@pytest.fixture
def jwt_service() -> JWTService:
    return JWTService(Settings(database_url=DATABASE_URL, secret_key=REAL_SECRET))


@pytest.fixture
def hasher() -> CountingHasher:
    return CountingHasher()


@pytest.fixture
def users() -> InMemoryUserRepository:
    return InMemoryUserRepository()


async def _register(users, hasher, email: str = "known@example.com") -> None:
    await RegisterUser(users, hasher).execute(
        RegisterUserCommand(email=email, password="password123")
    )
    hasher.verified.clear()


async def test_an_unknown_email_still_costs_a_hash_verification(users, hasher, jwt_service) -> None:
    use_case = AuthenticateUser(users, hasher, jwt_service)

    with pytest.raises(InvalidCredentialsError):
        await use_case.execute("nobody@example.com", "password123")

    assert hasher.verified == [hasher.dummy_hash()]


async def test_both_login_failures_verify_exactly_once(users, hasher, jwt_service) -> None:
    await _register(users, hasher)
    use_case = AuthenticateUser(users, hasher, jwt_service)

    with pytest.raises(InvalidCredentialsError):
        await use_case.execute("known@example.com", "not-the-password")
    known_verifications = len(hasher.verified)

    hasher.verified.clear()
    with pytest.raises(InvalidCredentialsError):
        await use_case.execute("nobody@example.com", "not-the-password")

    assert known_verifications == len(hasher.verified) == 1


def test_the_dummy_hash_is_fixed_and_matches_no_password() -> None:
    hasher = Argon2PasswordHasher()
    dummy = hasher.dummy_hash()

    # Fixed: a hash generated per call would cost an extra Argon2 hash on every
    # failed login, which is slower than a real verify, not equal to it.
    assert Argon2PasswordHasher().dummy_hash() == dummy
    assert not hasher.verify("password123", dummy)
    assert not hasher.verify("", dummy)


def test_production_refuses_to_start_on_the_placeholder_secret() -> None:
    with pytest.raises(ValueError, match="SECRET_KEY"):
        Settings(database_url=DATABASE_URL, app_env="production", secret_key=DEFAULT_SECRET_KEY)

    with pytest.raises(ValueError, match="SECRET_KEY"):
        Settings(
            database_url=DATABASE_URL,
            app_env="PROD",
            secret_key=f"{PLACEHOLDER_SECRET_PREFIX}_to_a_random_secret",
        )


@pytest.mark.parametrize(
    "secret_key",
    [
        pytest.param("", id="empty"),
        pytest.param("x", id="one-character"),
        pytest.param("x" * (MIN_SECRET_KEY_LENGTH - 1), id="one-short-of-the-minimum"),
    ],
)
def test_production_refuses_to_start_on_a_short_secret(secret_key: str) -> None:
    # A key that is not the placeholder can still be guessable, and the error
    # message promises a minimum length, so the check has to enforce one.
    with pytest.raises(ValueError, match="SECRET_KEY"):
        Settings(database_url=DATABASE_URL, app_env="production", secret_key=secret_key)


def test_production_starts_on_a_real_secret_and_development_is_left_alone() -> None:
    assert (
        Settings(database_url=DATABASE_URL, app_env="production", secret_key=REAL_SECRET).secret_key
        == REAL_SECRET
    )
    # Development keeps working on the placeholder, and on a short key too:
    # otherwise a fresh clone could not run the app at all.
    assert (
        Settings(
            database_url=DATABASE_URL, app_env="development", secret_key=DEFAULT_SECRET_KEY
        ).secret_key
        == DEFAULT_SECRET_KEY
    )
    assert (
        Settings(database_url=DATABASE_URL, app_env="development", secret_key="x").secret_key == "x"
    )
