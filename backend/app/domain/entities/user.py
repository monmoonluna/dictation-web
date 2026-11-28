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


@dataclass
class User:
    id: uuid.UUID
    email: Email
    password_hash: PasswordHash
    full_name: str | None = None
    is_active: bool = True
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    @classmethod
    def register(
        cls,
        email: Email,
        password_hash: PasswordHash,
        full_name: str | None = None,
    ) -> "User":
        """Create a brand new user. The id is assigned by the domain, not the DB."""
        return cls(
            id=uuid.uuid4(),
            email=email,
            password_hash=password_hash,
            full_name=full_name.strip() if full_name else None,
        )

    def ensure_can_log_in(self) -> None:
        if not self.is_active:
            raise InactiveUserError("This account is disabled")

    def change_password(self, password_hash: PasswordHash) -> None:
        self.password_hash = password_hash
        self.updated_at = datetime.now(UTC)
