"""Every model must be imported here so Alembic can see it."""

from app.infrastructure.database.models.attempt_model import AttemptModel
from app.infrastructure.database.models.attempt_word_error_model import AttemptWordErrorModel
from app.infrastructure.database.models.practice_session_model import PracticeSessionModel
from app.infrastructure.database.models.user_model import UserModel

__all__ = [
    "AttemptModel",
    "AttemptWordErrorModel",
    "PracticeSessionModel",
    "UserModel",
]
