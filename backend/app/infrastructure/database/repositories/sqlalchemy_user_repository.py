"""SQLAlchemy implementation of UserRepository.

This is the only place that knows both the entity and the table.
"""

from uuid import UUID

from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities.user import User
from app.domain.repositories.user_repository import UserPage, UserRepository
from app.domain.value_objects.email import Email
from app.domain.value_objects.password_hash import PasswordHash
from app.domain.value_objects.role import Role
from app.infrastructure.database.models.user_model import UserModel


class SqlAlchemyUserRepository(UserRepository):
    """Translates between the User entity and the users table.

    `update` takes entity field names, so a use case never has to know a
    column is called `hashed_password`.
    """

    COLUMN_BY_FIELD = {
        "full_name": "full_name",
        "is_active": "is_active",
        "role": "role",
        "password_hash": "hashed_password",
        "password_changed_at": "password_changed_at",
    }

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_by_id(self, entity_id: UUID) -> User | None:
        model = await self._session.get(UserModel, entity_id)
        return self._to_entity(model) if model else None

    async def find_all(self) -> list[User]:
        result = await self._session.execute(select(UserModel).order_by(UserModel.created_at))
        return [self._to_entity(model) for model in result.scalars()]

    async def list_page(self, limit: int, offset: int) -> UserPage:
        total = await self._session.scalar(select(func.count()).select_from(UserModel))
        result = await self._session.execute(
            select(UserModel)
            .order_by(UserModel.created_at, UserModel.id)
            .limit(limit)
            .offset(offset)
        )
        return UserPage(
            items=[self._to_entity(model) for model in result.scalars()],
            total=total or 0,
            limit=limit,
            offset=offset,
        )

    async def lock_active_admins(self) -> list[UUID]:
        # READ COMMITTED: a caller that waited for the lock has the WHERE
        # clause checked again on the committed row, so an admin demoted by
        # the transaction it waited for is no longer in its result.
        result = await self._session.execute(
            select(UserModel.id)
            .where(UserModel.role == Role.ADMIN.value, UserModel.is_active.is_(True))
            .order_by(UserModel.id)
            .with_for_update()
        )
        return list(result.scalars())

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
        # `updated_at` is filled by the server, so it must be read back
        # explicitly: a lazy load here would run outside the async context.
        await self._session.refresh(model)
        return self._to_entity(model)

    async def update(self, entity_id: UUID, changes: dict[str, object]) -> User:
        model = await self._session.get(UserModel, entity_id)
        if model is None:
            raise KeyError(entity_id)

        for field, value in changes.items():
            column = self.COLUMN_BY_FIELD.get(field)
            if column is None:
                raise KeyError(f"Unknown field for User: {field}")
            setattr(model, column, self._to_column_value(value))

        await self._session.flush()
        # The `onupdate` column is expired by the flush; refresh it here or
        # reading it later raises MissingGreenlet.
        await self._session.refresh(model)
        return self._to_entity(model)

    async def delete(self, entity_id: UUID) -> None:
        model = await self._session.get(UserModel, entity_id)
        if model is not None:
            await self._session.delete(model)
            await self._session.flush()

    @staticmethod
    def _to_column_value(value: object) -> object:
        if isinstance(value, PasswordHash):
            return value.value
        if isinstance(value, Role):
            return value.value
        return value

    @staticmethod
    def _to_entity(model: UserModel) -> User:
        return User(
            id=model.id,
            email=Email(model.email),
            password_hash=PasswordHash(model.hashed_password),
            full_name=model.full_name,
            is_active=model.is_active,
            role=Role(model.role),
            password_changed_at=model.password_changed_at,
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
            role=entity.role.value,
            password_changed_at=entity.password_changed_at,
        )
