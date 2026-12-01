"""Register a new account."""

from dataclasses import dataclass

from app.domain.entities.user import User
from app.domain.exceptions import EmailAlreadyExistsError
from app.domain.ports.password_hasher import PasswordHasher
from app.domain.repositories.user_repository import UserRepository
from app.domain.value_objects.email import Email


@dataclass(frozen=True)
class RegisterUserCommand:
    email: str
    password: str
    full_name: str | None = None


class RegisterUser:
    """Depends on the interfaces only, never on SQLAlchemy or argon2."""

    def __init__(self, users: UserRepository, hasher: PasswordHasher) -> None:
        self._users = users
        self._hasher = hasher

    async def execute(self, command: RegisterUserCommand) -> User:
        email = Email(command.email)

        if await self._users.exists_by_email(email):
            raise EmailAlreadyExistsError("This email is already registered")

        user = User.register(
            email=email,
            password_hash=self._hasher.hash(command.password),
            full_name=command.full_name,
        )
        return await self._users.save(user)
