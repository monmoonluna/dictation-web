"""Unit tests for shared pure media validation helpers."""

from __future__ import annotations

import pytest

from app.domain.exceptions import InvalidMediaError, UnsupportedMediaFormatError
from app.domain.services.media_validation import (
    HEADER_READ_BYTES,
    extract_media_format,
    has_valid_magic_bytes,
    validate_media_filename,
    validate_media_magic_bytes,
)


def test_header_read_bytes_constant_covers_all_supported_signatures() -> None:
    assert HEADER_READ_BYTES >= 12


@pytest.mark.parametrize("filename", ["talk.mp3", "Lesson_01-final.WAV", "voice.note.m4a"])
def test_validate_media_filename_accepts_safe_names(filename: str) -> None:
    assert validate_media_filename(filename) == filename


@pytest.mark.parametrize(
    "filename",
    ["", ".", "..", "a/b.mp3", "a\\b.mp3", "../evil.mp3", "bad\x00.mp3"],
)
def test_validate_media_filename_rejects_unsafe_names(filename: str) -> None:
    with pytest.raises(InvalidMediaError, match="Invalid media filename"):
        validate_media_filename(filename)


@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        ("talk.mp3", "mp3"),
        ("CLIP.WAV", "wav"),
        ("video.Mp4", "mp4"),
        ("voice.M4A", "m4a"),
        ("my.lesson.mp3", "mp3"),
    ],
)
def test_extract_media_format_normalizes_allowed_extensions(filename: str, expected: str) -> None:
    assert extract_media_format(filename) == expected


@pytest.mark.parametrize("filename", ["noext", "doc.txt", "archive.ogg", "script.exe"])
def test_extract_media_format_rejects_missing_or_unsupported_extension(filename: str) -> None:
    with pytest.raises(UnsupportedMediaFormatError):
        extract_media_format(filename)


@pytest.mark.parametrize("filename", [".mp3", "   .mp3"])
def test_extract_media_format_rejects_empty_stem(filename: str) -> None:
    with pytest.raises(InvalidMediaError, match="Invalid media filename"):
        extract_media_format(filename)


@pytest.mark.parametrize(
    ("fmt", "header"),
    [
        ("mp3", b"ID3\x04\x00\x00\x00\x00\x00\x00"),
        ("mp3", b"\xff\xfb\x90\x00"),
        ("wav", b"RIFF\x24\x00\x00\x00WAVEfmt "),
        ("mp4", b"\x00\x00\x00\x18ftypmp42"),
        ("m4a", b"\x00\x00\x00\x20ftypM4A "),
    ],
)
def test_validate_media_magic_bytes_accepts_matching_headers(fmt: str, header: bytes) -> None:
    assert has_valid_magic_bytes(fmt, header) is True
    validate_media_magic_bytes(fmt, header)


@pytest.mark.parametrize(
    ("fmt", "header"),
    [
        ("mp3", b"RIFF\x24\x00\x00\x00WAVEfmt "),
        ("mp3", b"\xff"),
        ("wav", b"RIFF\x24\x00\x00\x00AVI "),
        ("wav", b"RIFF\x24\x00"),
        ("mp4", b"not-an-mp4-file"),
        ("m4a", b"\x00\x00\x00ftyp"),
        ("ogg", b"OggS\x00\x02"),
    ],
)
def test_validate_media_magic_bytes_rejects_mismatched_or_truncated_headers(
    fmt: str,
    header: bytes,
) -> None:
    assert has_valid_magic_bytes(fmt, header) is False
    with pytest.raises(UnsupportedMediaFormatError, match=f"declared format '{fmt}'"):
        validate_media_magic_bytes(fmt, header)
