"""Request and response bodies for the profile and settings endpoints."""

from pydantic import BaseModel, Field

from app.api.schemas.validation import NameText
from app.domain.entities.user_settings import MAX_PLAYBACK_SPEED, MIN_PLAYBACK_SPEED
from app.domain.value_objects.difficulty import Difficulty

MIN_PASSWORD_LENGTH = 8


class UpdateProfileRequest(BaseModel):
    full_name: NameText | None = None


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=128)


class SettingsRequest(BaseModel):
    playback_speed: float = Field(ge=MIN_PLAYBACK_SPEED, le=MAX_PLAYBACK_SPEED)
    difficulty: Difficulty


class SettingsResponse(BaseModel):
    playback_speed: float
    difficulty: Difficulty
