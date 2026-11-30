"""JWT creation and verification."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt

from app.domain.exceptions import InvalidTokenError
from app.domain.ports.token_service import TokenClaims, TokenService, TokenType
from app.infrastructure.config.settings import Settings


class JWTService(TokenService):
    """Takes Settings by injection, so tests can use their own secret."""

    def __init__(self, settings: Settings) -> None:
        self._secret = settings.secret_key
        self._algorithm = settings.algorithm
        self._access_ttl = timedelta(minutes=settings.access_token_expire_minutes)
        self._refresh_ttl = timedelta(days=settings.refresh_token_expire_days)

    def create_access_token(self, user_id: UUID) -> str:
        return self._encode(user_id, TokenType.ACCESS, self._access_ttl)

    def create_refresh_token(self, user_id: UUID) -> str:
        return self._encode(user_id, TokenType.REFRESH, self._refresh_ttl)

    def decode(self, token: str, expected_type: TokenType) -> TokenClaims:
        """Return the claims, or raise InvalidTokenError.

        The token type is checked on purpose: without it a refresh token
        would be accepted as an access token.
        """
        try:
            payload = jwt.decode(token, self._secret, algorithms=[self._algorithm])
        except jwt.PyJWTError as exc:
            raise InvalidTokenError("Invalid or expired token") from exc

        if payload.get("type") != expected_type.value:
            raise InvalidTokenError(f"Expected a {expected_type.value} token")

        subject = payload.get("sub")
        if not subject:
            raise InvalidTokenError("Token has no subject")

        issued_at = payload.get("iat")
        if issued_at is None:
            raise InvalidTokenError("Token has no issued-at claim")

        try:
            return TokenClaims(
                user_id=UUID(subject),
                issued_at=datetime.fromtimestamp(issued_at, tz=UTC),
            )
        except ValueError as exc:
            raise InvalidTokenError("Token subject is not a user id") from exc

    def _encode(self, user_id: UUID, token_type: TokenType, ttl: timedelta) -> str:
        now = datetime.now(UTC)
        payload = {
            "sub": str(user_id),
            "type": token_type.value,
            "iat": now,
            "exp": now + ttl,
        }
        return jwt.encode(payload, self._secret, algorithm=self._algorithm)
