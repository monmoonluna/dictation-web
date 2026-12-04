"""Unit tests for UTC streak computation."""

from datetime import date

from app.domain.services.streak import compute_streak


def test_compute_streak_empty() -> None:
    assert compute_streak([], date(2026, 11, 28)) == (0, 0)


def test_compute_streak_consecutive_including_today() -> None:
    days = [date(2026, 11, 26), date(2026, 11, 27), date(2026, 11, 28), date(2026, 11, 28)]
    assert compute_streak(days, date(2026, 11, 28)) == (3, 3)


def test_compute_streak_yesterday_keeps_current_alive() -> None:
    days = [date(2026, 11, 25), date(2026, 11, 26), date(2026, 11, 27)]
    assert compute_streak(days, date(2026, 11, 28)) == (3, 3)


def test_compute_streak_broken_keeps_longest() -> None:
    days = [
        date(2026, 11, 10),
        date(2026, 11, 11),
        date(2026, 11, 12),
        date(2026, 11, 13),
        date(2026, 11, 25),
    ]
    assert compute_streak(days, date(2026, 11, 28)) == (0, 4)
