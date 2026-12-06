from enum import StrEnum


class AuditAction(StrEnum):
    """What was done, as `<target>.<verb>`.

    Stored as text, so a value must never be renamed once rows carry it: add a
    new one instead.
    """

    USER_ACCESS_CHANGED = "user.access_changed"
    USER_PASSWORD_CHANGED = "user.password_changed"
    LESSON_APPROVED = "lesson.approved"
    LESSON_DELETED = "lesson.deleted"
    AUTH_LOGIN_FAILED = "auth.login_failed"
