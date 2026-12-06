"""Which media preparer the worker process runs with (`choose_preparer`).

Default: B's real ingestion behind the `MediaPreparer` port. Demo mode (the
WORKER_DEMO_MODE variable) keeps the fake pair for machines without FFmpeg.
"""

from pathlib import Path

from app.infrastructure.config.settings import Settings
from app.infrastructure.media.ingestion_media_preparer import IngestionMediaPreparer
from app.worker.__main__ import choose_preparer


def settings(**overrides: object) -> Settings:
    return Settings(database_url="postgresql+asyncpg://u:p@localhost/x", **overrides)  # type: ignore[arg-type]


def test_demo_mode_is_off_by_default() -> None:
    assert settings().worker_demo_mode is False


def test_by_default_the_worker_uses_the_real_ingestion(tmp_path: Path) -> None:
    preparer = choose_preparer(settings(media_storage_path=str(tmp_path)))

    assert isinstance(preparer, IngestionMediaPreparer)
    assert preparer._media_root == tmp_path.resolve()  # the folder the API uploads into


def test_demo_mode_leaves_the_choice_to_build_worker() -> None:
    assert choose_preparer(settings(worker_demo_mode=True)) is None
