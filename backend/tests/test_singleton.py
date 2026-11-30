"""Evidence for the Singleton pattern: one instance, resolved through DI."""

from app.infrastructure.config.settings import get_settings
from app.infrastructure.database.session import get_engine, get_session_factory


def test_settings_is_a_single_instance() -> None:
    assert get_settings() is get_settings()


def test_engine_and_session_factory_are_single_instances() -> None:
    assert get_engine() is get_engine()
    assert get_session_factory() is get_session_factory()


def test_the_cache_can_be_cleared_for_tests() -> None:
    """A classic Singleton cannot do this, which is why it is avoided here."""
    first = get_settings()
    get_settings.cache_clear()

    assert get_settings() is not first
