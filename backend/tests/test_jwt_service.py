from datetime import timedelta
from uuid import uuid4

import pytest

from app.domain.exceptions import InvalidTokenError
from app.domain.ports.token_service import TokenType
from app.infrastructure.config.settings import Settings
from app.infrastructure.security.jwt_service import JWTService


def make_service(**overrides) -> JWTService:
    settings = Settings(
        database_url="postgresql+asyncpg://test:test@localhost/test",
        secret_key="unit-test-secret-at-least-32-bytes-long",
        **overrides,
    )
    return JWTService(settings)


def test_access_token_round_trip() -> None:
    service = make_service()
    user_id = uuid4()

    token = service.create_access_token(user_id)

    assert service.decode(token, TokenType.ACCESS).user_id == user_id


def test_refresh_token_is_rejected_as_access_token() -> None:
    """Without the type claim a refresh token would open the whole API."""
    service = make_service()
    token = service.create_refresh_token(uuid4())

    with pytest.raises(InvalidTokenError):
        service.decode(token, TokenType.ACCESS)


def test_expired_token_is_rejected() -> None:
    service = make_service(access_token_expire_minutes=-1)
    token = service.create_access_token(uuid4())

    with pytest.raises(InvalidTokenError):
        service.decode(token, TokenType.ACCESS)


def test_token_signed_with_another_secret_is_rejected() -> None:
    token = make_service().create_access_token(uuid4())
    other = JWTService(
        Settings(
            database_url="postgresql+asyncpg://test:test@localhost/test",
            secret_key="a-different-secret-also-32-bytes-long",
        )
    )

    with pytest.raises(InvalidTokenError):
        other.decode(token, TokenType.ACCESS)


def test_garbage_is_rejected() -> None:
    with pytest.raises(InvalidTokenError):
        make_service().decode("not-a-token", TokenType.ACCESS)


def test_refresh_lives_longer_than_access() -> None:
    service = make_service()

    assert service._refresh_ttl > service._access_ttl
    assert service._refresh_ttl >= timedelta(days=1)
