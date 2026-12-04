"""Every model must be imported here so Alembic can see it."""

from app.infrastructure.database.models.attempt_model import AttemptModel
from app.infrastructure.database.models.attempt_word_error_model import AttemptWordErrorModel
from app.infrastructure.database.models.audit_log_model import AuditLogModel
from app.infrastructure.database.models.job_model import JobModel
from app.infrastructure.database.models.lesson_model import LessonModel
from app.infrastructure.database.models.practice_session_model import PracticeSessionModel
from app.infrastructure.database.models.sentence_model import SentenceModel
from app.infrastructure.database.models.user_model import UserModel
from app.infrastructure.database.models.user_settings_model import UserSettingsModel

__all__ = [
    "AttemptModel",
    "AttemptWordErrorModel",
    "AuditLogModel",
    "JobModel",
    "LessonModel",
    "PracticeSessionModel",
    "SentenceModel",
    "UserModel",
    "UserSettingsModel",
]
