"""Lifecycle of a lesson, as a value object rather than a free-form string."""

from enum import StrEnum


class LessonStatus(StrEnum):
    DRAFT = "draft"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"
