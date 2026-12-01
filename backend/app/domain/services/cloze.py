"""Cloze blank-index generation for dictation practice."""

from app.domain.entities.practice_session import PracticeMode

_STEP_BY_DIFFICULTY = {
    "easy": 4,
    "normal": 3,
    "hard": 2,
}


def compute_cloze_indexes(
    tokens: list[str],
    mode: PracticeMode | str,
    difficulty: str | None = None,
) -> list[int]:
    """Return 0-based token indexes to blank out in cloze mode, or [] in full mode."""
    mode_value = mode.value if isinstance(mode, PracticeMode) else mode
    if mode_value != PracticeMode.CLOZE.value or not tokens:
        return []

    step = _STEP_BY_DIFFICULTY.get((difficulty or "normal").lower(), 3)
    indexes = [idx for idx in range(len(tokens)) if idx % step == 1]
    if not indexes and len(tokens) > 0:
        indexes = [0]
    return indexes
