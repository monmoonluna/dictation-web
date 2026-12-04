"""MediaStoragePort: how application use cases persist and delete raw uploaded media."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator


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
    async def delete(self, relative_path: str) -> None:
        """Remove the stored file at `relative_path` if present (idempotent)."""
