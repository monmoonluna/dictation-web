"""Unit tests for pure media hash service."""

from __future__ import annotations

import hashlib
import io

import pytest

from app.domain.services.media_hash import compute_media_sha256


def test_compute_sha256_for_bytes_like_inputs() -> None:
    payload = b"dictation-audio-sample-payload"
    expected = hashlib.sha256(payload).hexdigest()

    assert compute_media_sha256(payload) == expected
    assert compute_media_sha256(bytearray(payload)) == expected
    assert compute_media_sha256(memoryview(payload)) == expected


def test_compute_sha256_for_seekable_stream_preserves_cursor() -> None:
    payload = b"stream-content-" * 1024
    expected = hashlib.sha256(payload).hexdigest()
    stream = io.BytesIO(payload)
    stream.seek(15)

    digest = compute_media_sha256(stream, chunk_size=128)

    assert digest == expected
    assert stream.tell() == 15


def test_compute_sha256_for_non_seekable_stream() -> None:
    payload = b"non-seekable-binary-stream"
    expected = hashlib.sha256(payload).hexdigest()

    class NonSeekableStream:
        def __init__(self, data: bytes) -> None:
            self._buf = io.BytesIO(data)

        def seekable(self) -> bool:
            return False

        def read(self, size: int = -1) -> bytes:
            return self._buf.read(size)

    digest = compute_media_sha256(NonSeekableStream(payload), chunk_size=8)  # type: ignore[arg-type]
    assert digest == expected


@pytest.mark.parametrize("invalid_chunk_size", [0, -1, -1024])
def test_compute_sha256_rejects_non_positive_chunk_size(invalid_chunk_size: int) -> None:
<<<<<<< HEAD
    with pytest.raises(ValueError, match="chunk_size must be a positive integer"):
        compute_media_sha256(b"data", chunk_size=invalid_chunk_size)


def test_compute_sha256_rejects_invalid_source_type() -> None:
    with pytest.raises(TypeError, match="bytes-like or a readable binary stream"):
        compute_media_sha256("not-a-binary-source")  # type: ignore[arg-type]
=======
    with pytest.raises(ValueError, match="positive integer"):
        compute_media_sha256(b"abc", chunk_size=invalid_chunk_size)


def test_compute_sha256_rejects_unsupported_source_type() -> None:
    with pytest.raises(TypeError, match="bytes-like or a readable binary stream"):
        compute_media_sha256("not-bytes")  # type: ignore[arg-type]
>>>>>>> 582a4ee3d3a91140116c1cfa75e0a28aba21dc6d
