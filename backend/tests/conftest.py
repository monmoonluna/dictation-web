"""Test setup: a throwaway configuration so no real database is needed."""

import os

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://test:test@localhost:5432/test")
os.environ.setdefault("SECRET_KEY", "test-secret-not-used-in-production")
os.environ.setdefault("APP_ENV", "test")
# Off for the suite: with a limit on, every login in every test would try to
# count itself in Redis. tests/test_rate_limit.py turns them back on, against
# an in-memory limiter.
os.environ.setdefault("RATE_LIMIT_LOGIN_ATTEMPTS", "0")
os.environ.setdefault("RATE_LIMIT_LOGIN_ADDRESS_ATTEMPTS", "0")
os.environ.setdefault("RATE_LIMIT_JOB_SUBMISSIONS", "0")
os.environ.setdefault("RATE_LIMIT_JOB_STREAMS", "0")
os.environ.setdefault("RATE_LIMIT_JOB_STREAMS_CONCURRENT", "0")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.infrastructure.config.settings import get_settings  # noqa: E402
from app.main import create_app  # noqa: E402


@pytest.fixture(autouse=True)
def _clear_settings_cache():
    """Settings is cached; drop it between tests so overrides take effect."""
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())
