"""Unit tests for LocalFileSource and FakeMediaSource."""

from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path

import pytest

from app.infrastructure.adapters.sources.local_file_source import LocalFileSource
from tests.fakes.fake_media_source import FakeMediaSource

VALID_MP3_BYTES = b"ID3\x04\x00\x00\x00\x00\x00\x00sample-mp3-audio-data"
VALID_RAW_MPEG_MP3_BYTES = b"\xff\xfb\x90\x00\x00\x00\x00\x00sample-raw-mpeg-frame"
VALID_WAV_BYTES = b"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00"
VALID_MP4_BYTES = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom"
VALID_M4A_BYTES = b"\x00\x00\x00\x20ftypM4A \x00\x00\x00\x00M4A mp42"
TEST_MAX_SIZE_BYTES = 50 * 1024 * 1024


@pytest.mark.parametrize(
    ("filename", "payload", "expected_format", "expected_mime"),
    [
        ("lecture.mp3", VALID_MP3_BYTES, "mp3", "audio/mpeg"),
        ("raw_frame.mp3", VALID_RAW_MPEG_MP3_BYTES, "mp3", "audio/mpeg"),
        ("record.wav", VALID_WAV_BYTES, "wav", "audio/wav"),
        ("video.mp4", VALID_MP4_BYTES, "mp4", "video/mp4"),
        ("voice.m4a", VALID_M4A_BYTES, "m4a", "audio/mp4"),
    ],
)
def test_local_file_source_reads_file_from_disk(
    tmp_path: Path,
    filename: str,
    payload: bytes,
    expected_format: str,
    expected_mime: str,
) -> None:
    file_path = tmp_path / filename
    file_path.write_bytes(payload)

    source = LocalFileSource(file_path, max_size_bytes=TEST_MAX_SIZE_BYTES, duration_seconds=45.0)
    media = asyncio.run(source.get_media())
    metadata = asyncio.run(source.get_metadata())
    content_hash = asyncio.run(source.compute_hash())

    assert media.buffer == payload
    assert media.filename == filename
    assert media.mime_type == expected_mime

    assert metadata.format == expected_format
    assert metadata.size_bytes == len(payload)
    assert metadata.duration_seconds == 45.0

    assert content_hash == hashlib.sha256(payload).hexdigest()


def test_local_file_source_reads_from_in_memory_bytes() -> None:
    source = LocalFileSource(
        content=VALID_MP3_BYTES,
        filename="Uploaded_Audio.MP3",
        duration_seconds=12.0,
        max_size_bytes=TEST_MAX_SIZE_BYTES,
    )

    media = asyncio.run(source.get_media())
    metadata = asyncio.run(source.get_metadata())
    content_hash = asyncio.run(source.compute_hash())

    assert media.buffer == VALID_MP3_BYTES
    assert media.filename == "Uploaded_Audio.MP3"
    assert media.mime_type == "audio/mpeg"
    assert metadata.format == "mp3"
    assert metadata.size_bytes == len(VALID_MP3_BYTES)
    assert metadata.duration_seconds == 12.0
    assert content_hash == hashlib.sha256(VALID_MP3_BYTES).hexdigest()


def test_fake_media_source_tracks_calls_and_hashes() -> None:
    fake = FakeMediaSource(
        buffer=VALID_MP3_BYTES,
        filename="test.mp3",
        duration_seconds=30.0,
    )

    media = asyncio.run(fake.get_media())
    metadata = asyncio.run(fake.get_metadata())
    digest = asyncio.run(fake.compute_hash())

    assert fake.get_media_calls == 1
    assert fake.get_metadata_calls == 1
    assert media.filename == "test.mp3"
    assert metadata.duration_seconds == 30.0
    assert digest == hashlib.sha256(VALID_MP3_BYTES).hexdigest()
