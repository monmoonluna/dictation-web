"""User persistence contract.

Extends the shared BaseRepository port, so there is exactly one CRUD
contract in the project.
"""

from abc import abstractmethod
from uuid import UUID

from app.domain.entities.user import User
from app.domain.ports.repository import BaseRepository
from app.domain.value_objects.email import Email


class UserRepository(BaseRepository[User, UUID]):
    @abstractmethod
    async def find_by_email(self, email: Email) -> User | None:
        """Return the user with this email, or None."""

    @abstractmethod
    async def exists_by_email(self, email: Email) -> bool:
        """True when the email is already taken."""
