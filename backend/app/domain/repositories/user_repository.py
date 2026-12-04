"""User persistence contract.

Extends the shared BaseRepository port, so there is exactly one CRUD
contract in the project.
"""

from abc import abstractmethod
from dataclasses import dataclass
from uuid import UUID

from app.domain.entities.user import User
from app.domain.ports.repository import BaseRepository
from app.domain.value_objects.email import Email


@dataclass(frozen=True)
class UserPage:
    items: list[User]
    total: int
    limit: int
    offset: int


class UserRepository(BaseRepository[User, UUID]):
    @abstractmethod
    async def list_page(self, limit: int, offset: int) -> UserPage:
        """One page of every user, oldest first. `total` ignores limit/offset.

        Oldest first, with the id as a tie-break, so a page does not shift
        under the admin when someone registers while they are reading it.
        """

    @abstractmethod
    async def lock_active_admins(self) -> list[UUID]:
        """Ids of every active admin, locked until the transaction ends.

        For a change that takes admin rights away. Two such changes then run
        one after the other, and the second sees what the first did: an adapter
        must lock the rows, in id order so two callers cannot deadlock, and
        must not return an admin the first caller has just demoted or locked.
        """

    @abstractmethod
    async def find_by_email(self, email: Email) -> User | None:
        """Return the user with this email, or None."""

    @abstractmethod
    async def exists_by_email(self, email: Email) -> bool:
        """True when the email is already taken."""
