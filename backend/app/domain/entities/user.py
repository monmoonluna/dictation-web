"""User entity.

Plain Python on purpose: no SQLAlchemy here. The repository translates
between this entity and `UserModel`, which is what keeps the domain
independent of the database.
"""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from app.domain.exceptions import InactiveUserError
from app.domain.value_objects.email import Email
from app.domain.value_objects.password_hash import PasswordHash
from app.domain.value_objects.role import Role


@dataclass
class User:
    id: uuid.UUID
    email: Email
    password_hash: PasswordHash
    full_name: str | None = None
    is_active: bool = True
    role: Role = Role.USER
    password_changed_at: datetime | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    @classmethod
    def register(
        cls,
        email: Email,
        password_hash: PasswordHash,
        full_name: str | None = None,
        role: Role = Role.USER,
    ) -> "User":
        """Create a brand new user. The id is assigned by the domain, not the DB."""
        return cls(
            id=uuid.uuid4(),
            email=email,
            password_hash=password_hash,
            full_name=full_name.strip() if full_name else None,
            role=role,
        )

    @property
    def is_admin(self) -> bool:
        return self.role is Role.ADMIN

    def ensure_can_log_in(self) -> None:
        if not self.is_active:
            raise InactiveUserError("This account is disabled")

    def rename(self, full_name: str | None) -> None:
        self.full_name = full_name.strip() if full_name else None
        self.updated_at = datetime.now(UTC)

    def set_active(self, is_active: bool) -> None:
        """Lock or unlock the account. A locked account fails `ensure_can_log_in`
        on its very next request, so existing tokens stop working at once."""
        self.is_active = is_active
        self.updated_at = datetime.now(UTC)

    def change_role(self, role: Role) -> None:
        self.role = role
        self.updated_at = datetime.now(UTC)

    def change_password(self, password_hash: PasswordHash) -> None:
        """Changing the password also invalidates tokens issued before now."""
        self.password_hash = password_hash
        self.password_changed_at = datetime.now(UTC)
        self.updated_at = self.password_changed_at

    def was_issued_before_password_change(self, issued_at: datetime) -> bool:
        """JWT `iat` is truncated to whole seconds.

        Comparing it against the exact change time errs towards rejecting a
        token minted in the same second as the change, which is the safe
        direction: the user simply logs in again.
        """
        if self.password_changed_at is None:
            return False
        return issued_at.timestamp() < self.password_changed_at.timestamp()
