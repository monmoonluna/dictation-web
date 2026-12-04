"""Check credentials and issue a token pair."""

from dataclasses import dataclass

from app.domain.exceptions import InvalidCredentialsError, InvalidEmailError
from app.domain.ports.password_hasher import PasswordHasher
from app.domain.ports.token_service import TokenService
from app.domain.repositories.user_repository import UserRepository
from app.domain.value_objects.email import Email


@dataclass(frozen=True)
class TokenPair:
    access_token: str
    refresh_token: str


class AuthenticateUser:
    def __init__(
        self,
        users: UserRepository,
        hasher: PasswordHasher,
        jwt_service: TokenService,
    ) -> None:
        self._users = users
        self._hasher = hasher
        self._jwt = jwt_service

    async def execute(self, email: str, password: str) -> TokenPair:
        try:
            parsed_email = Email(email)
        except InvalidEmailError as exc:
            # Same error as a wrong password: never reveal which part failed.
            raise InvalidCredentialsError("Incorrect email or password") from exc

        user = await self._users.find_by_email(parsed_email)

        if user is None:
            # Verify against a fixed dummy hash anyway. Returning here would
            # answer in a few milliseconds where a real account costs a full
            # Argon2 verify, and that difference alone tells a caller which
            # addresses are registered.
            self._hasher.verify(password, self._hasher.dummy_hash())
            raise InvalidCredentialsError("Incorrect email or password")

        if not self._hasher.verify(password, user.password_hash):
            raise InvalidCredentialsError("Incorrect email or password")

        user.ensure_can_log_in()

        return TokenPair(
            access_token=self._jwt.create_access_token(user.id),
            refresh_token=self._jwt.create_refresh_token(user.id),
        )
