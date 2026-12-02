<<<<<<< HEAD
"""Unit tests for media input validation rules."""
=======
"""Unit tests for LocalFileSource validation and ingestion error handling."""
>>>>>>> 582a4ee3d3a91140116c1cfa75e0a28aba21dc6d

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from app.api.middleware.error_handlers import STATUS_BY_ERROR, resolve_status_code
from app.domain.exceptions import (
<<<<<<< HEAD
=======
    DomainError,
>>>>>>> 582a4ee3d3a91140116c1cfa75e0a28aba21dc6d
    IngestionError,
    InvalidMediaError,
    MediaNotFoundError,
    MediaTooLargeError,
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
    assert UnsupportedMediaFormatError.code == "UNSUPPORTED_MEDIA_FORMAT"


def test_error_handlers_map_ingestion_exceptions_to_http_status_codes() -> None:
<<<<<<< HEAD
=======
    assert STATUS_BY_ERROR[IngestionError] == 400
    assert STATUS_BY_ERROR[InvalidMediaError] == 400
>>>>>>> 582a4ee3d3a91140116c1cfa75e0a28aba21dc6d
    assert STATUS_BY_ERROR[MediaNotFoundError] == 404
    assert STATUS_BY_ERROR[MediaTooLargeError] == 413
    assert STATUS_BY_ERROR[UnsupportedMediaFormatError] == 415
    assert STATUS_BY_ERROR[UnsupportedSourceError] == 501
<<<<<<< HEAD
    assert IngestionError not in STATUS_BY_ERROR
    assert InvalidMediaError not in STATUS_BY_ERROR
=======
>>>>>>> 582a4ee3d3a91140116c1cfa75e0a28aba21dc6d


def test_error_status_resolution_walks_mro_and_defaults_to_400() -> None:
    class CustomTooLargeError(MediaTooLargeError):
        code = "CUSTOM_TOO_LARGE"

<<<<<<< HEAD
    class UnmappedIngestionError(IngestionError):
        code = "UNMAPPED_INGESTION"

    assert resolve_status_code(CustomTooLargeError("too large")) == 413
    assert resolve_status_code(UnmappedIngestionError("generic")) == 400
=======
    class UnmappedDomainError(DomainError):
        code = "UNMAPPED_DOMAIN"

    assert resolve_status_code(CustomTooLargeError("too large")) == 413
    assert resolve_status_code(UnmappedDomainError("generic")) == 400
>>>>>>> 582a4ee3d3a91140116c1cfa75e0a28aba21dc6d


def test_constructor_rejects_missing_file_and_content(max_size_bytes: int) -> None:
    with pytest.raises(ValueError, match="Either file_path or content must be provided"):
        LocalFileSource(max_size_bytes=max_size_bytes)


<<<<<<< HEAD
=======
def test_constructor_rejects_both_file_and_content(tmp_path: Path, max_size_bytes: int) -> None:
    file_path = tmp_path / "sample.mp3"
    file_path.write_bytes(VALID_MP3_BYTES)

    with pytest.raises(ValueError, match="not both"):
        LocalFileSource(
            file_path,
            content=VALID_MP3_BYTES,
            max_size_bytes=max_size_bytes,
        )


>>>>>>> 582a4ee3d3a91140116c1cfa75e0a28aba21dc6d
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


<<<<<<< HEAD
def test_missing_file_on_disk_raises_media_not_found_error(
=======
def test_missing_file_on_disk_raises_media_not_found_error_without_leaking_path(
>>>>>>> 582a4ee3d3a91140116c1cfa75e0a28aba21dc6d
    tmp_path: Path,
    max_size_bytes: int,
) -> None:
    missing = tmp_path / "does_not_exist.mp3"
    source = LocalFileSource(missing, max_size_bytes=max_size_bytes)

    with pytest.raises(MediaNotFoundError) as exc_info:
        asyncio.run(source.get_metadata())
    assert exc_info.value.code == "MEDIA_NOT_FOUND"
<<<<<<< HEAD
=======
    assert "does_not_exist.mp3" in str(exc_info.value)
    assert str(tmp_path) not in str(exc_info.value)
>>>>>>> 582a4ee3d3a91140116c1cfa75e0a28aba21dc6d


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


def test_spoofed_header_signature_is_rejected_by_default(max_size_bytes: int) -> None:
    spoofed = LocalFileSource(
        content=b"<html>not an mp3 file</html>",
        filename="spoofed.mp3",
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
