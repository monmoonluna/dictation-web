"""Read and update a user's practice settings."""

from dataclasses import dataclass
from uuid import UUID

from app.domain.entities.user_settings import UserSettings
from app.domain.repositories.user_settings_repository import UserSettingsRepository
from app.domain.value_objects.difficulty import Difficulty


@dataclass(frozen=True)
class UpdateSettingsCommand:
    user_id: UUID
    playback_speed: float
    difficulty: Difficulty


class GetSettings:
    def __init__(self, settings: UserSettingsRepository) -> None:
        self._settings = settings

    async def execute(self, user_id: UUID) -> UserSettings:
        """Defaults are returned for a user who never changed anything."""
        existing = await self._settings.find_by_user_id(user_id)
        return existing or UserSettings(user_id=user_id)


class UpdateSettings:
    def __init__(self, settings: UserSettingsRepository) -> None:
        self._settings = settings

    async def execute(self, command: UpdateSettingsCommand) -> UserSettings:
        current = await self._settings.find_by_user_id(command.user_id)
        if current is None:
            current = UserSettings(user_id=command.user_id)

        current.update(command.playback_speed, command.difficulty)
        return await self._settings.save(current)
