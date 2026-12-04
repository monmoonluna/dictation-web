"""Pure UTC streak calculation service."""

from collections.abc import Sequence
from datetime import date, timedelta


def compute_streak(days: Sequence[date], today: date) -> tuple[int, int]:
    """Compute (current_streak, longest_streak) from UTC practice dates.

    If `today` has no practice yet, a streak ending yesterday remains active.
    """
    unique_days = sorted({d for d in days if d <= today})
    if not unique_days:
        return (0, 0)

    longest = 1
    run = 1
    for idx in range(1, len(unique_days)):
        if unique_days[idx] == unique_days[idx - 1] + timedelta(days=1):
            run += 1
            if run > longest:
                longest = run
        else:
            run = 1

    day_set = set(unique_days)
    anchor: date | None = None
    if today in day_set:
        anchor = today
    elif (today - timedelta(days=1)) in day_set:
        anchor = today - timedelta(days=1)

    current = 0
    while anchor is not None and anchor in day_set:
        current += 1
        anchor -= timedelta(days=1)

    return (current, longest)
