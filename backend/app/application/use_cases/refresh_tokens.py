"""Exchange a refresh token for a new token pair."""

from app.application.use_cases.authenticate_user import TokenPair
from app.domain.exceptions import InvalidTokenError
from app.domain.ports.token_service import TokenService, TokenType
from app.domain.repositories.user_repository import UserRepository


class RefreshTokens:
    def __init__(self, users: UserRepository, jwt_service: TokenService) -> None:
        self._users = users
        self._jwt = jwt_service

    async def execute(self, refresh_token: str) -> TokenPair:
        claims = self._jwt.decode(refresh_token, TokenType.REFRESH)
        user = await self._users.find_by_id(claims.user_id)

        if user is None:
            raise InvalidTokenError("Token does not belong to a known user")

        if user.was_issued_before_password_change(claims.issued_at):
            raise InvalidTokenError("Token was issued before the password changed")

        user.ensure_can_log_in()

        return TokenPair(
            access_token=self._jwt.create_access_token(user.id),
            refresh_token=self._jwt.create_refresh_token(user.id),
        )
