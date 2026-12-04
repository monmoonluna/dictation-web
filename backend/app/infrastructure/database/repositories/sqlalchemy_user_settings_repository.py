"""SQLAlchemy implementation of UserSettingsRepository."""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities.user_settings import UserSettings
from app.domain.repositories.user_settings_repository import UserSettingsRepository
from app.domain.value_objects.difficulty import Difficulty
from app.infrastructure.database.models.user_settings_model import UserSettingsModel


class SqlAlchemyUserSettingsRepository(UserSettingsRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_by_user_id(self, user_id: UUID) -> UserSettings | None:
        model = await self._session.get(UserSettingsModel, user_id)
        return self._to_entity(model) if model else None

    async def save(self, settings: UserSettings) -> UserSettings:
        model = await self._session.get(UserSettingsModel, settings.user_id)

        if model is None:
            model = UserSettingsModel(user_id=settings.user_id)
            self._session.add(model)

        model.playback_speed = settings.playback_speed
        model.difficulty = settings.difficulty.value

        await self._session.flush()
        return self._to_entity(model)

    @staticmethod
    def _to_entity(model: UserSettingsModel) -> UserSettings:
        return UserSettings(
            user_id=model.user_id,
            playback_speed=model.playback_speed,
            difficulty=Difficulty(model.difficulty),
        )
