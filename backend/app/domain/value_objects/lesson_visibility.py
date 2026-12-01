"""Who can see a lesson.

A string rather than a boolean `is_public`, because task 7.2 is an admin
approval queue: a lesson can be waiting for review, which no boolean can say.
"""

from enum import StrEnum


class LessonVisibility(StrEnum):
    PRIVATE = "private"
    PENDING_REVIEW = "pending_review"
    PUBLIC = "public"
