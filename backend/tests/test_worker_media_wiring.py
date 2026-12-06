"""Which media preparer the worker process runs with (`choose_preparer`).

Default: B's real ingestion behind the `MediaPreparer` port. Demo mode (the
WORKER_DEMO_MODE variable) keeps the fake pair for machines without FFmpeg.
"""

import logging
from pathlib import Path

import pytest

from app.infrastructure.config.settings import Settings
from app.infrastructure.media.fake_media_preparer import FakeMediaPreparer
from app.infrastructure.media.ingestion_media_preparer import IngestionMediaPreparer
from app.worker.__main__ import choose_preparer


@pytest.fixture(autouse=True)
def _no_demo_mode_from_the_shell(monkeypatch: pytest.MonkeyPatch) -> None:
    # A developer who runs the worker in demo mode has this set in the shell: the
    # tests must not depend on it. `settings()` below also ignores backend/.env.
    monkeypatch.delenv("WORKER_DEMO_MODE", raising=False)


def settings(**overrides: object) -> Settings:
    return Settings(
        database_url="postgresql+asyncpg://u:p@localhost/x",
        _env_file=None,
        **overrides,  # type: ignore[arg-type]
    )


def test_demo_mode_is_off_by_default() -> None:
    assert settings().worker_demo_mode is False


def test_by_default_the_worker_uses_the_real_ingestion(tmp_path: Path) -> None:
    preparer = choose_preparer(settings(media_storage_path=str(tmp_path)))

    assert isinstance(preparer, IngestionMediaPreparer)
    assert preparer._media_root == tmp_path.resolve()  # the folder the API uploads into


def test_demo_mode_chooses_the_fake_preparer_explicitly() -> None:
    # Explicit, so `build_worker` does not log its "no media preparer configured"
    # warning, which is meant for the accident, not for an operator's choice.
    assert isinstance(choose_preparer(settings(worker_demo_mode=True)), FakeMediaPreparer)


def test_demo_mode_does_not_need_the_media_folder(tmp_path: Path) -> None:
    missing = tmp_path / "no-such-folder"

    assert isinstance(
        choose_preparer(settings(worker_demo_mode=True, media_storage_path=str(missing))),
        FakeMediaPreparer,
    )


def test_a_missing_media_folder_stops_the_worker_at_startup(tmp_path: Path) -> None:
    # With real ingestion every job would fail PERMANENTLY (MediaNotFoundError is
    # permanent in `IngestionMediaPreparer`): refuse to start instead.
    missing = tmp_path / "no-such-folder"

    with pytest.raises(RuntimeError, match="MEDIA_STORAGE_PATH") as caught:
        choose_preparer(settings(media_storage_path=str(missing)))

    assert str(missing.resolve()) in str(caught.value)  # says which folder it looked at
    assert "WORKER_DEMO_MODE" in str(caught.value)  # and how to run without media


def test_a_file_where_the_media_folder_should_be_stops_the_worker(tmp_path: Path) -> None:
    not_a_folder = tmp_path / "media"
    not_a_folder.write_bytes(b"")

    with pytest.raises(RuntimeError, match="MEDIA_STORAGE_PATH"):
        choose_preparer(settings(media_storage_path=str(not_a_folder)))


def test_the_resolved_media_folder_is_logged(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # A relative MEDIA_STORAGE_PATH resolves against the worker's working directory:
    # the log shows where that really is, so two processes can be compared.
    with caplog.at_level(logging.INFO, logger="app.worker.__main__"):
        choose_preparer(settings(media_storage_path=str(tmp_path)))

    assert str(tmp_path.resolve()) in caplog.text


def test_demo_mode_is_logged_as_a_choice(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="app.worker.__main__"):
        choose_preparer(settings(worker_demo_mode=True))

    assert "WORKER_DEMO_MODE" in caplog.text
    assert [r for r in caplog.records if r.levelno >= logging.WARNING] == []
