"""MediaStoragePort: how application use cases persist and delete raw uploaded media."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass


@dataclass(frozen=True)
class StoredMedia:
    """An open read over one stored file, plus what a response needs about it.

    `size_bytes` is read once with the file, not computed by the caller, so the
    Content-Length a client is promised comes from the same stat as the bytes
    it will receive.
    """

    chunks: AsyncIterator[bytes]
    size_bytes: int
    filename: str


class MediaStoragePort(ABC):
    """Driven port for storing uploaded media bytes under a server-issued relative path."""

    @abstractmethod
    async def save_stream(
        self,
        relative_path: str,
        chunks: AsyncIterator[bytes],
        *,
        max_size_bytes: int,
    ) -> int:
        """Persist a bounded byte stream at `relative_path` and return total bytes written.

        Raises `InvalidMediaError` for empty streams or unsafe paths, and
        `MediaTooLargeError` if total bytes exceed `max_size_bytes`.
        """

    @abstractmethod
    async def open_stream(self, relative_path: str) -> StoredMedia:
        """Open the stored file at `relative_path` for reading.

        Raises `InvalidMediaError` for unsafe paths, `MediaNotFoundError` when
        the row points at a file that is not there (a wiped volume, a restored
        database), and `MediaUnreadableError` for any other storage failure.

        Streaming, not whole-file: a 50 MB upload must not sit in memory just
        to be handed to a client.
        """

    @abstractmethod
    async def delete(self, relative_path: str) -> None:
        """Remove the stored file at `relative_path` if present (idempotent)."""
