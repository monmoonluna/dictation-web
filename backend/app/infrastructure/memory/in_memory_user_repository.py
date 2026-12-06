"""In-memory UserRepository.

Hand this to B, C and D: a use case can be exercised with it without a
database, which is the point of the Repository pattern.
"""

from uuid import UUID

from app.domain.entities.user import User
from app.domain.repositories.user_repository import UserPage, UserRepository
from app.domain.value_objects.email import Email


class InMemoryUserRepository(UserRepository):
    def __init__(self, users: list[User] | None = None) -> None:
        self._users: dict[UUID, User] = {user.id: user for user in (users or [])}

    async def find_by_id(self, entity_id: UUID) -> User | None:
        return self._users.get(entity_id)

    async def find_all(self) -> list[User]:
        return list(self._users.values())

    async def list_page(self, limit: int, offset: int) -> UserPage:
        ordered = sorted(self._users.values(), key=lambda u: (u.created_at, u.id))
        return UserPage(
            items=ordered[offset : offset + limit],
            total=len(ordered),
            limit=limit,
            offset=offset,
        )

    async def lock_active_admins(self) -> list[UUID]:
        # Nothing to lock: one event loop, and no await between read and write.
        return sorted(u.id for u in self._users.values() if u.is_admin and u.is_active)

    async def find_by_email(self, email: Email) -> User | None:
        return next((u for u in self._users.values() if u.email == email), None)

    async def exists_by_email(self, email: Email) -> bool:
        return await self.find_by_email(email) is not None

    async def save(self, entity: User) -> User:
        # Insert, not upsert -- see InMemoryLessonRepository.save.
        if entity.id in self._users:
            raise ValueError(f"User {entity.id} already exists; use update()")
        self._users[entity.id] = entity
        return entity

    async def update(self, entity_id: UUID, changes: dict[str, object]) -> User:
        user = self._users[entity_id]
        for key, value in changes.items():
            setattr(user, key, value)
        return user

    async def delete(self, entity_id: UUID) -> None:
        self._users.pop(entity_id, None)
