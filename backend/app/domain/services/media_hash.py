"""Pure domain service for computing media content hashes."""

from __future__ import annotations

import hashlib
from typing import BinaryIO

_DEFAULT_CHUNK_SIZE: int = 1024 * 1024  # 1 MB
type HashableMedia = bytes | bytearray | memoryview | BinaryIO


def compute_media_sha256(
    source: HashableMedia,
    chunk_size: int = _DEFAULT_CHUNK_SIZE,
) -> str:
    """Compute the SHA-256 hex digest of raw bytes or a binary stream.

    If `source` is a seekable stream, its original cursor position is preserved
    so downstream storage/upload steps can read from the same offset.
    """
    if chunk_size <= 0:
        raise ValueError("chunk_size must be a positive integer")

    if isinstance(source, (bytes, bytearray, memoryview)):
        return hashlib.sha256(source).hexdigest()

    if not hasattr(source, "read"):
        raise TypeError("source must be bytes-like or a readable binary stream")

    digest = hashlib.sha256()
    initial_pos: int | None = None

    try:
        if source.seekable():
            initial_pos = source.tell()
            source.seek(0)
    except (AttributeError, OSError):
        initial_pos = None

    try:
        while chunk := source.read(chunk_size):
            digest.update(chunk)
    finally:
        if initial_pos is not None:
            source.seek(initial_pos)

    return digest.hexdigest()
