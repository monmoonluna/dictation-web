"""Use cases run with the in-memory repository: no database involved.

This is the evidence for the Repository pattern (task 10.3).
"""

import pytest

from app.application.use_cases.authenticate_user import AuthenticateUser
from app.application.use_cases.refresh_tokens import RefreshTokens
from app.application.use_cases.register_user import RegisterUser, RegisterUserCommand
from app.domain.exceptions import (
    EmailAlreadyExistsError,
    InactiveUserError,
    InvalidCredentialsError,
    InvalidEmailError,
    InvalidTokenError,
)
from app.domain.ports.token_service import TokenType
from app.infrastructure.config.settings import Settings
from app.infrastructure.memory.in_memory_user_repository import InMemoryUserRepository
from app.infrastructure.security.jwt_service import JWTService
from app.infrastructure.security.password_hasher import Argon2PasswordHasher


@pytest.fixture
def users() -> InMemoryUserRepository:
    return InMemoryUserRepository()


@pytest.fixture
def hasher() -> Argon2PasswordHasher:
    return Argon2PasswordHasher()


@pytest.fixture
def jwt_service() -> JWTService:
    return JWTService(
        Settings(
            database_url="postgresql+asyncpg://test:test@localhost/test",
            secret_key="unit-test-secret-at-least-32-bytes-long",
        )
    )


async def test_register_stores_a_user(users, hasher) -> None:
    user = await RegisterUser(users, hasher).execute(
        RegisterUserCommand(email="New.User@Example.com", password="password123")
    )

    assert user.email.value == "new.user@example.com"
    assert await users.find_by_id(user.id) is user


async def test_register_never_stores_the_plaintext(users, hasher) -> None:
    user = await RegisterUser(users, hasher).execute(
        RegisterUserCommand(email="a@b.co", password="password123")
    )

    assert "password123" not in user.password_hash.value


async def test_register_rejects_a_duplicate_email(users, hasher) -> None:
    use_case = RegisterUser(users, hasher)
    await use_case.execute(RegisterUserCommand(email="a@b.co", password="password123"))

    with pytest.raises(EmailAlreadyExistsError):
        await use_case.execute(RegisterUserCommand(email="A@B.CO", password="password123"))


async def test_register_rejects_an_invalid_email(users, hasher) -> None:
    with pytest.raises(InvalidEmailError):
        await RegisterUser(users, hasher).execute(
            RegisterUserCommand(email="not-an-email", password="password123")
        )


async def test_login_returns_a_usable_token_pair(users, hasher, jwt_service) -> None:
    await RegisterUser(users, hasher).execute(
        RegisterUserCommand(email="a@b.co", password="password123")
    )

    tokens = await AuthenticateUser(users, hasher, jwt_service).execute("a@b.co", "password123")

    assert jwt_service.decode(tokens.access_token, TokenType.ACCESS).user_id
    assert jwt_service.decode(tokens.refresh_token, TokenType.REFRESH).user_id


@pytest.mark.parametrize(
    ("email", "password"),
    [("a@b.co", "wrong-password"), ("missing@b.co", "password123"), ("bad-email", "password123")],
)
async def test_login_failures_all_look_the_same(
    users, hasher, jwt_service, email, password
) -> None:
    """Unknown email and wrong password must not be distinguishable."""
    await RegisterUser(users, hasher).execute(
        RegisterUserCommand(email="a@b.co", password="password123")
    )

    with pytest.raises(InvalidCredentialsError):
        await AuthenticateUser(users, hasher, jwt_service).execute(email, password)


async def test_disabled_user_cannot_log_in(users, hasher, jwt_service) -> None:
    user = await RegisterUser(users, hasher).execute(
        RegisterUserCommand(email="a@b.co", password="password123")
    )
    user.is_active = False

    with pytest.raises(InactiveUserError):
        await AuthenticateUser(users, hasher, jwt_service).execute("a@b.co", "password123")


async def test_refresh_issues_new_tokens(users, hasher, jwt_service) -> None:
    await RegisterUser(users, hasher).execute(
        RegisterUserCommand(email="a@b.co", password="password123")
    )
    tokens = await AuthenticateUser(users, hasher, jwt_service).execute("a@b.co", "password123")

    refreshed = await RefreshTokens(users, jwt_service).execute(tokens.refresh_token)

    assert jwt_service.decode(refreshed.access_token, TokenType.ACCESS).user_id


async def test_access_token_cannot_be_used_to_refresh(users, hasher, jwt_service) -> None:
    await RegisterUser(users, hasher).execute(
        RegisterUserCommand(email="a@b.co", password="password123")
    )
    tokens = await AuthenticateUser(users, hasher, jwt_service).execute("a@b.co", "password123")

    with pytest.raises(InvalidTokenError):
        await RefreshTokens(users, jwt_service).execute(tokens.access_token)
