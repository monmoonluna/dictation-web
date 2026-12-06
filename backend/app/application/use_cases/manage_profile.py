"""Profile use cases: rename and change password."""

from dataclasses import dataclass
from uuid import UUID

from app.domain.entities.audit_entry import AuditEntry
from app.domain.entities.user import User
from app.domain.exceptions import InvalidCredentialsError, UserNotFoundError
from app.domain.ports.password_hasher import PasswordHasher
from app.domain.repositories.audit_log import AuditLog
from app.domain.repositories.user_repository import UserRepository
from app.domain.value_objects.audit_action import AuditAction


@dataclass(frozen=True)
class UpdateProfileCommand:
    user_id: UUID
    full_name: str | None = None


@dataclass(frozen=True)
class ChangePasswordCommand:
    user_id: UUID
    current_password: str
    new_password: str


class UpdateProfile:
    def __init__(self, users: UserRepository) -> None:
        self._users = users

    async def execute(self, command: UpdateProfileCommand) -> User:
        user = await self._load(command.user_id)
        user.rename(command.full_name)
        return await self._users.update(user.id, {"full_name": user.full_name})

    async def _load(self, user_id: UUID) -> User:
        user = await self._users.find_by_id(user_id)
        if user is None:
            raise UserNotFoundError("User no longer exists")
        return user


class ChangePassword:
    def __init__(self, users: UserRepository, hasher: PasswordHasher, audit: AuditLog) -> None:
        self._users = users
        self._hasher = hasher
        self._audit = audit

    async def execute(self, command: ChangePasswordCommand) -> User:
        user = await self._users.find_by_id(command.user_id)
        if user is None:
            raise UserNotFoundError("User no longer exists")

        # Knowing the current password is required: an stolen access token
        # must not be enough to take the account over.
        if not self._hasher.verify(command.current_password, user.password_hash):
            raise InvalidCredentialsError("Current password is incorrect")

        user.change_password(self._hasher.hash(command.new_password))

        updated = await self._users.update(
            user.id,
            {
                "password_hash": user.password_hash,
                "password_changed_at": user.password_changed_at,
            },
        )
        # That it changed, and when. Never the password, old or new, or its hash.
        await self._audit.record(
            AuditEntry.of(
                AuditAction.USER_PASSWORD_CHANGED,
                actor_id=user.id,
                actor_email=user.email.value,
                target_id=user.id,
                target_label=user.email.value,
            )
        )
        return updated
