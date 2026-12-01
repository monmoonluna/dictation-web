"""CEFR language level of a lesson.

Deliberately NOT `Difficulty`. Those are two different things that got merged
once already: `level` is a property of the material, `Difficulty`
(easy/normal/hard) is a property of how the user wants to practise and lives
in `user_settings`.
"""

from enum import StrEnum


class LessonLevel(StrEnum):
    A1 = "A1"
    A2 = "A2"
    B1 = "B1"
    B2 = "B2"
    C1 = "C1"
