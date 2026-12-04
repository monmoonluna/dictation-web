"""In-memory UserSettingsRepository, for tests and for B, C and D."""

from uuid import UUID

from app.domain.entities.user_settings import UserSettings
from app.domain.repositories.user_settings_repository import UserSettingsRepository


class InMemoryUserSettingsRepository(UserSettingsRepository):
    def __init__(self) -> None:
        self._rows: dict[UUID, UserSettings] = {}

    async def find_by_user_id(self, user_id: UUID) -> UserSettings | None:
        return self._rows.get(user_id)

    async def save(self, settings: UserSettings) -> UserSettings:
        self._rows[settings.user_id] = settings
        return settings
