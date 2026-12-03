"""MediaSourceFactory for creating media source instances."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.domain.exceptions import UnsupportedSourceError
from app.domain.ports.media_source import MediaSource

# Allow builders to accept source-specific configuration (e.g., max_size_bytes, api_key).
type SourceBuilder = Callable[..., MediaSource]


class MediaSourceFactory:
    """Factory with a registry: adding a new source never edits this class.

    Registration happens in one place (e.g., app/container.py).
    """

    def __init__(self) -> None:
        self._builders: dict[str, SourceBuilder] = {}

    def register(self, kind: str, builder: SourceBuilder) -> None:
        normalized_kind = kind.strip().lower()
        if not normalized_kind:
            raise ValueError("Media source kind cannot be empty")
        if not callable(builder):
            raise TypeError("Media source builder must be callable")
        if normalized_kind in self._builders:
            raise ValueError(f"Media source '{normalized_kind}' is already registered")
        self._builders[normalized_kind] = builder

    def create(self, kind: str, *args: Any, **kwargs: Any) -> MediaSource:
        normalized_kind = kind.strip().lower()
        try:
            builder = self._builders[normalized_kind]
        except KeyError:
            raise UnsupportedSourceError(
                f"No media source registered for '{kind}'. "
                f"Supported kinds: {', '.join(self.kinds()) or 'none'}"
            ) from None
        return builder(*args, **kwargs)

    def is_registered(self, kind: str) -> bool:
        return kind.strip().lower() in self._builders

    def kinds(self) -> list[str]:
        return sorted(self._builders)
