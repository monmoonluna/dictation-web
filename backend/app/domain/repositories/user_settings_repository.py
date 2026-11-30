"""Persistence contract for user settings."""

from abc import ABC, abstractmethod
from uuid import UUID

from app.domain.entities.user_settings import UserSettings


class UserSettingsRepository(ABC):
    @abstractmethod
    async def find_by_user_id(self, user_id: UUID) -> UserSettings | None:
        """Return the stored settings, or None when the user never saved any."""

    @abstractmethod
    async def save(self, settings: UserSettings) -> UserSettings:
        """Insert or update the settings row."""
