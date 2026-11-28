"""SQLAlchemy implementation of UserRepository.

This is the only place that knows both the entity and the table.
"""

from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities.user import User
from app.domain.repositories.user_repository import UserRepository
from app.domain.value_objects.email import Email
from app.domain.value_objects.password_hash import PasswordHash
from app.infrastructure.database.models.user_model import UserModel


class SqlAlchemyUserRepository(UserRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_by_id(self, entity_id: UUID) -> User | None:
        model = await self._session.get(UserModel, entity_id)
        return self._to_entity(model) if model else None

    async def find_all(self) -> list[User]:
        result = await self._session.execute(select(UserModel).order_by(UserModel.created_at))
        return [self._to_entity(model) for model in result.scalars()]

    async def find_by_email(self, email: Email) -> User | None:
        result = await self._session.execute(
            select(UserModel).where(UserModel.email == email.value)
        )
        model = result.scalar_one_or_none()
        return self._to_entity(model) if model else None

    async def exists_by_email(self, email: Email) -> bool:
        result = await self._session.execute(select(exists().where(UserModel.email == email.value)))
        return bool(result.scalar())

    async def save(self, entity: User) -> User:
        model = self._to_model(entity)
        self._session.add(model)
        await self._session.flush()
        return self._to_entity(model)

    async def update(self, entity_id: UUID, changes: dict[str, object]) -> User:
        model = await self._session.get(UserModel, entity_id)
        if model is None:
            raise KeyError(entity_id)

        for key, value in changes.items():
            setattr(model, key, value)

        await self._session.flush()
        return self._to_entity(model)

    async def delete(self, entity_id: UUID) -> None:
        model = await self._session.get(UserModel, entity_id)
        if model is not None:
            await self._session.delete(model)
            await self._session.flush()

    @staticmethod
    def _to_entity(model: UserModel) -> User:
        return User(
            id=model.id,
            email=Email(model.email),
            password_hash=PasswordHash(model.hashed_password),
            full_name=model.full_name,
            is_active=model.is_active,
            created_at=model.created_at,
            updated_at=model.updated_at,
        )

    @staticmethod
    def _to_model(entity: User) -> UserModel:
        return UserModel(
            id=entity.id,
            email=entity.email.value,
            hashed_password=entity.password_hash.value,
            full_name=entity.full_name,
            is_active=entity.is_active,
        )
