"""Shared fixtures for media ingestion unit tests."""

from __future__ import annotations

import pytest


@pytest.fixture
def max_size_bytes() -> int:
    """Small default upload cap for unit tests so fixtures stay lightweight."""
    return 64 * 1024
