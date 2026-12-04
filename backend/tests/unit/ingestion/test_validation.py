"""Unit tests for LocalFileSource validation and ingestion error handling."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

import pytest

from app.api.middleware.error_handlers import STATUS_BY_ERROR, resolve_status_code
from app.domain.exceptions import (
    DomainError,
    IngestionError,
    InvalidMediaError,
    MediaNotFoundError,
    MediaTooLargeError,
    MediaUnreadableError,
    UnsupportedMediaFormatError,
    UnsupportedSourceError,
)
from app.infrastructure.adapters.sources.local_file_source import LocalFileSource

VALID_MP3_BYTES = b"ID3\x04\x00\x00\x00\x00\x00\x00valid-mp3-content"


def test_ingestion_exceptions_expose_stable_error_codes() -> None:
    assert UnsupportedSourceError.code == "UNSUPPORTED_SOURCE"
    assert InvalidMediaError.code == "INVALID_MEDIA"
    assert MediaNotFoundError.code == "MEDIA_NOT_FOUND"
    assert MediaTooLargeError.code == "MEDIA_TOO_LARGE"
    assert MediaUnreadableError.code == "MEDIA_UNREADABLE"
    assert UnsupportedMediaFormatError.code == "UNSUPPORTED_MEDIA_FORMAT"


def test_error_handlers_map_ingestion_exceptions_to_http_status_codes() -> None:
    assert STATUS_BY_ERROR[IngestionError] == 400
    assert STATUS_BY_ERROR[InvalidMediaError] == 400
    assert STATUS_BY_ERROR[MediaNotFoundError] == 404
    assert STATUS_BY_ERROR[MediaTooLargeError] == 413
    assert STATUS_BY_ERROR[UnsupportedMediaFormatError] == 415
    assert STATUS_BY_ERROR[MediaUnreadableError] == 500
    assert STATUS_BY_ERROR[UnsupportedSourceError] == 501
    assert resolve_status_code(MediaUnreadableError("storage read failed")) == 500


def test_error_status_resolution_walks_mro_and_defaults_to_400() -> None:
    class CustomTooLargeError(MediaTooLargeError):
        code = "CUSTOM_TOO_LARGE"

    class UnmappedDomainError(DomainError):
        code = "UNMAPPED_DOMAIN"

    assert resolve_status_code(CustomTooLargeError("too large")) == 413
    assert resolve_status_code(UnmappedDomainError("generic")) == 400


def test_constructor_rejects_missing_file_and_content(max_size_bytes: int) -> None:
    with pytest.raises(ValueError, match="Either file_path or content must be provided"):
        LocalFileSource(max_size_bytes=max_size_bytes)


def test_constructor_rejects_both_file_and_content(tmp_path: Path, max_size_bytes: int) -> None:
    file_path = tmp_path / "sample.mp3"
    file_path.write_bytes(VALID_MP3_BYTES)

    with pytest.raises(ValueError, match="not both"):
        LocalFileSource(
            file_path,
            content=VALID_MP3_BYTES,
            max_size_bytes=max_size_bytes,
        )


@pytest.mark.parametrize("bad_max_size", [0, -10])
def test_constructor_rejects_non_positive_max_size(bad_max_size: int) -> None:
    with pytest.raises(ValueError, match="max_size_bytes must be a positive integer"):
        LocalFileSource(content=VALID_MP3_BYTES, filename="a.mp3", max_size_bytes=bad_max_size)


def test_constructor_rejects_negative_duration(max_size_bytes: int) -> None:
    with pytest.raises(ValueError, match="duration_seconds cannot be negative"):
        LocalFileSource(
            content=VALID_MP3_BYTES,
            filename="a.mp3",
            duration_seconds=-1.0,
            max_size_bytes=max_size_bytes,
        )


@pytest.mark.parametrize("bad_duration", [float("nan"), float("inf"), float("-inf")])
def test_constructor_rejects_non_finite_duration(
    bad_duration: float,
    max_size_bytes: int,
) -> None:
    with pytest.raises(ValueError, match="duration_seconds must be a finite number"):
        LocalFileSource(
            content=VALID_MP3_BYTES,
            filename="a.mp3",
            duration_seconds=bad_duration,
            max_size_bytes=max_size_bytes,
        )


def test_missing_file_on_disk_logs_full_path_and_raises_without_leaking_path(
    tmp_path: Path,
    max_size_bytes: int,
    caplog: pytest.LogCaptureFixture,
) -> None:
    missing = tmp_path / "does_not_exist.mp3"
    source = LocalFileSource(missing, max_size_bytes=max_size_bytes)

    with (
        caplog.at_level(
            logging.WARNING,
            logger="app.infrastructure.adapters.sources.local_file_source",
        ),
        pytest.raises(MediaNotFoundError) as exc_info,
    ):
        asyncio.run(source.get_metadata())

    assert exc_info.value.code == "MEDIA_NOT_FOUND"
    assert "does_not_exist.mp3" in str(exc_info.value)
    assert str(tmp_path) not in str(exc_info.value)
    assert str(missing) in caplog.text


def test_unreadable_file_oserror_raises_media_unreadable_error_without_leaking_path(
    tmp_path: Path,
    max_size_bytes: int,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    sample = tmp_path / "unreadable.mp3"
    sample.write_bytes(VALID_MP3_BYTES)
    source = LocalFileSource(sample, max_size_bytes=max_size_bytes)

    def _raise_permission_error(self: Path, *args: object, **kwargs: object) -> object:
        raise PermissionError(f"denied: {self}")

    monkeypatch.setattr(Path, "open", _raise_permission_error)

    with (
        caplog.at_level(
            logging.WARNING,
            logger="app.infrastructure.adapters.sources.local_file_source",
        ),
        pytest.raises(MediaUnreadableError) as exc_info,
    ):
        asyncio.run(source.get_metadata())

    assert exc_info.value.code == "MEDIA_UNREADABLE"
    assert "unreadable.mp3" in str(exc_info.value)
    assert str(tmp_path) not in str(exc_info.value)
    assert str(sample) in caplog.text


def test_toctou_file_not_found_on_open_raises_media_not_found_error(
    tmp_path: Path,
    max_size_bytes: int,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    sample = tmp_path / "vanished.mp3"
    sample.write_bytes(VALID_MP3_BYTES)
    source = LocalFileSource(sample, max_size_bytes=max_size_bytes)

    def _raise_not_found(self: Path, *args: object, **kwargs: object) -> object:
        raise FileNotFoundError(f"gone: {self}")

    monkeypatch.setattr(Path, "open", _raise_not_found)

    with (
        caplog.at_level(
            logging.WARNING,
            logger="app.infrastructure.adapters.sources.local_file_source",
        ),
        pytest.raises(MediaNotFoundError) as exc_info,
    ):
        asyncio.run(source.get_metadata())

    assert exc_info.value.code == "MEDIA_NOT_FOUND"
    assert "vanished.mp3" in str(exc_info.value)
    assert str(tmp_path) not in str(exc_info.value)
    assert str(sample) in caplog.text


def test_oserror_on_body_read_raises_media_unreadable_error_without_leaking_path(
    tmp_path: Path,
    max_size_bytes: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sample = tmp_path / "flaky.mp3"
    sample.write_bytes(VALID_MP3_BYTES)
    source = LocalFileSource(sample, max_size_bytes=max_size_bytes)

    real_open = Path.open
    open_calls = 0

    def _fail_on_second_open(self: Path, *args: object, **kwargs: object) -> object:
        nonlocal open_calls
        if self == sample:
            open_calls += 1
            if open_calls == 2:
                raise OSError(f"I/O failure at {self}")
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", _fail_on_second_open)

    with pytest.raises(MediaUnreadableError) as exc_info:
        asyncio.run(source.get_media())

    assert exc_info.value.code == "MEDIA_UNREADABLE"
    assert str(tmp_path) not in str(exc_info.value)


def test_empty_file_raises_invalid_media_error(tmp_path: Path, max_size_bytes: int) -> None:
    empty_file = tmp_path / "empty.mp3"
    empty_file.write_bytes(b"")
    source = LocalFileSource(empty_file, max_size_bytes=max_size_bytes)

    with pytest.raises(InvalidMediaError, match="cannot be empty"):
        asyncio.run(source.get_media())


def test_oversized_file_raises_media_too_large_error() -> None:
    source = LocalFileSource(
        content=VALID_MP3_BYTES,
        filename="large.mp3",
        max_size_bytes=10,
    )

    with pytest.raises(MediaTooLargeError, match="exceeds limit") as exc_info:
        asyncio.run(source.get_metadata())
    assert exc_info.value.code == "MEDIA_TOO_LARGE"


@pytest.mark.parametrize("bad_filename", ["no_extension", "notes.txt", "malware.exe", "clip.ogg"])
def test_unsupported_extension_raises_error(bad_filename: str, max_size_bytes: int) -> None:
    source = LocalFileSource(
        content=VALID_MP3_BYTES,
        filename=bad_filename,
        max_size_bytes=max_size_bytes,
        verify_signature=False,
    )

    with pytest.raises(UnsupportedMediaFormatError) as exc_info:
        asyncio.run(source.get_metadata())
    assert exc_info.value.code == "UNSUPPORTED_MEDIA_FORMAT"


@pytest.mark.parametrize(
    "unsafe_filename",
    [
        "../../etc/passwd.mp3",
        "..\\secret.wav",
        "/etc/passwd.mp3",
        "subdir/clip.mp3",
        "clip\x00.mp3",
        ".mp3",
        "   .mp3",
    ],
)
def test_unsafe_or_empty_stem_filename_raises_invalid_media_error(
    unsafe_filename: str,
    max_size_bytes: int,
) -> None:
    source = LocalFileSource(
        content=VALID_MP3_BYTES,
        filename=unsafe_filename,
        max_size_bytes=max_size_bytes,
    )

    with pytest.raises(InvalidMediaError) as exc_info:
        asyncio.run(source.get_metadata())
    assert exc_info.value.code == "INVALID_MEDIA"


def test_directory_path_raises_media_not_found_error_without_leaking_path(
    tmp_path: Path,
    max_size_bytes: int,
    caplog: pytest.LogCaptureFixture,
) -> None:
    directory = tmp_path / "folder.mp3"
    directory.mkdir()
    source = LocalFileSource(directory, max_size_bytes=max_size_bytes)

    with (
        caplog.at_level(
            logging.WARNING,
            logger="app.infrastructure.adapters.sources.local_file_source",
        ),
        pytest.raises(MediaNotFoundError) as exc_info,
    ):
        asyncio.run(source.get_metadata())

    assert exc_info.value.code == "MEDIA_NOT_FOUND"
    assert "folder.mp3" in str(exc_info.value)
    assert str(tmp_path) not in str(exc_info.value)
    assert str(directory) in caplog.text


def test_on_disk_file_at_exact_size_limit_passes_and_one_byte_over_fails(
    tmp_path: Path,
) -> None:
    limit = 64
    at_limit_file = tmp_path / "exact.mp3"
    at_limit_file.write_bytes(b"ID3" + b"\x00" * (limit - 3))
    at_limit_source = LocalFileSource(at_limit_file, max_size_bytes=limit)

    metadata = asyncio.run(at_limit_source.get_metadata())
    media = asyncio.run(at_limit_source.get_media())
    assert metadata.size_bytes == limit
    assert len(media.buffer) == limit

    over_limit_file = tmp_path / "over.mp3"
    over_limit_file.write_bytes(b"ID3" + b"\x00" * (limit - 2))
    over_limit_source = LocalFileSource(over_limit_file, max_size_bytes=limit)

    with pytest.raises(MediaTooLargeError, match="exceeds limit") as exc_info:
        asyncio.run(over_limit_source.get_metadata())
    assert exc_info.value.code == "MEDIA_TOO_LARGE"


def test_file_growing_after_stat_raises_media_too_large_error_on_read(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    limit = 64
    sample = tmp_path / "growing.mp3"
    sample.write_bytes(b"ID3" + b"\x00" * (limit - 3))
    source = LocalFileSource(sample, max_size_bytes=limit)

    real_open = Path.open
    grew = False

    class _GrowOnClose:
        def __init__(self, handle: object) -> None:
            self._handle = handle

        def __enter__(self) -> object:
            return self._handle.__enter__()  # type: ignore[attr-defined]

        def __exit__(self, *args: object) -> object:
            nonlocal grew
            result = self._handle.__exit__(*args)  # type: ignore[attr-defined]
            if not grew:
                grew = True
                with real_open(sample, "ab") as f:
                    f.write(b"\x00" * 128)
            return result

    def _open_then_grow(self: Path, *args: object, **kwargs: object) -> object:
        handle = real_open(self, *args, **kwargs)
        if self == sample and not grew:
            return _GrowOnClose(handle)
        return handle

    monkeypatch.setattr(Path, "open", _open_then_grow)

    with pytest.raises(MediaTooLargeError, match="exceeds limit") as exc_info:
        asyncio.run(source.get_media())
    assert exc_info.value.code == "MEDIA_TOO_LARGE"


def test_file_growing_after_stat_raises_media_too_large_error_on_compute_hash(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    limit = 64
    sample = tmp_path / "growing_hash.mp3"
    sample.write_bytes(b"ID3" + b"\x00" * (limit - 3))
    source = LocalFileSource(sample, max_size_bytes=limit)

    real_open = Path.open
    grew = False

    class _GrowOnClose:
        def __init__(self, handle: object) -> None:
            self._handle = handle

        def __enter__(self) -> object:
            return self._handle.__enter__()  # type: ignore[attr-defined]

        def __exit__(self, *args: object) -> object:
            nonlocal grew
            result = self._handle.__exit__(*args)  # type: ignore[attr-defined]
            if not grew:
                grew = True
                with real_open(sample, "ab") as f:
                    f.write(b"\x00" * 128)
            return result

    def _open_then_grow(self: Path, *args: object, **kwargs: object) -> object:
        handle = real_open(self, *args, **kwargs)
        if self == sample and not grew:
            return _GrowOnClose(handle)
        return handle

    monkeypatch.setattr(Path, "open", _open_then_grow)

    with pytest.raises(MediaTooLargeError, match="exceeds limit") as exc_info:
        asyncio.run(source.compute_hash())
    assert exc_info.value.code == "MEDIA_TOO_LARGE"


@pytest.mark.parametrize(
    ("filename", "payload"),
    [
        ("spoofed.mp3", b"<html>not an mp3 file</html>"),
        ("short.mp3", b"\xff"),
        ("spoofed.wav", b"RIFF\x24\x00\x00\x00AVI "),
        ("short.wav", b"RIFF\x24\x00"),
        ("spoofed.mp4", b"\x00\x00\x00\x18moovmp42"),
        ("short.mp4", b"\x00\x00\x00"),
        ("spoofed.m4a", b"ID3\x04\x00\x00\x00\x00\x00\x00"),
        ("short.m4a", b"\x00\x00\x00\x18ft"),
    ],
)
def test_spoofed_or_truncated_header_signature_is_rejected_by_default(
    filename: str,
    payload: bytes,
    max_size_bytes: int,
) -> None:
    spoofed = LocalFileSource(
        content=payload,
        filename=filename,
        max_size_bytes=max_size_bytes,
    )

    with pytest.raises(UnsupportedMediaFormatError, match="header does not match"):
        asyncio.run(spoofed.get_media())


def test_signature_check_can_be_disabled_for_raw_fixtures(max_size_bytes: int) -> None:
    raw_source = LocalFileSource(
        content=b"raw-fixture-without-magic-header",
        filename="fixture.mp3",
        max_size_bytes=max_size_bytes,
        verify_signature=False,
    )

    media = asyncio.run(raw_source.get_media())
    assert media.buffer == b"raw-fixture-without-magic-header"
