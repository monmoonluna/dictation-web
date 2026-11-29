"""Per-user practice preferences."""

import uuid
from dataclasses import dataclass

from app.domain.exceptions import InvalidSettingsError
from app.domain.value_objects.difficulty import Difficulty

MIN_PLAYBACK_SPEED = 0.5
MAX_PLAYBACK_SPEED = 2.0


@dataclass
class UserSettings:
    user_id: uuid.UUID
    playback_speed: float = 1.0
    difficulty: Difficulty = Difficulty.NORMAL

    def __post_init__(self) -> None:
        self._validate_speed(self.playback_speed)

    def update(self, playback_speed: float, difficulty: Difficulty) -> None:
        self._validate_speed(playback_speed)
        self.playback_speed = playback_speed
        self.difficulty = difficulty

    @staticmethod
    def _validate_speed(value: float) -> None:
        if not MIN_PLAYBACK_SPEED <= value <= MAX_PLAYBACK_SPEED:
            raise InvalidSettingsError(
                f"Playback speed must be between {MIN_PLAYBACK_SPEED} and {MAX_PLAYBACK_SPEED}"
            )
