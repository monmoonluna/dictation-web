"""Every model must be imported here so Alembic can see it."""

from app.infrastructure.database.models.user_model import UserModel
from app.infrastructure.database.models.user_settings_model import UserSettingsModel

__all__ = ["UserModel", "UserSettingsModel"]
