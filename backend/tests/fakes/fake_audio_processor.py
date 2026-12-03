"""Fake AudioProcessorPort implementation for unit tests."""

from __future__ import annotations

import math

from app.domain.ports.audio_processor import AudioProcessorPort, ProcessedAudio
from app.domain.ports.media_source import ALLOWED_MEDIA_FORMATS, MediaFile

DEFAULT_FAKE_WAV_BYTES: bytes = b"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00fake-16k-mono"


class FakeAudioProcessor(AudioProcessorPort):
    """In-memory AudioProcessorPort test double."""

    def __init__(
        self,
        *,
        output_buffer: bytes = DEFAULT_FAKE_WAV_BYTES,
        duration_seconds: float = 12.5,
        probed_duration_seconds: float | None = None,
    ) -> None:
        self._output_buffer = output_buffer
        self._duration_seconds = duration_seconds
        self._probed_duration_seconds = (
            duration_seconds if probed_duration_seconds is None else probed_duration_seconds
        )
        self.extract_calls: list[MediaFile] = []
        self.probe_calls: list[MediaFile] = []

    async def extract_and_normalize(
        self,
        media: MediaFile,
        *,
        target_sample_rate: int = 16_000,
        target_channels: int = 1,
        target_format: str = "wav",
        max_duration_seconds: float | None = None,
    ) -> ProcessedAudio:
        if target_sample_rate <= 0:
            raise ValueError("target_sample_rate must be a positive integer")
        if target_channels <= 0:
            raise ValueError("target_channels must be a positive integer")
        normalized_format = target_format.strip().lower().lstrip(".")
        if normalized_format not in ALLOWED_MEDIA_FORMATS:
            allowed = ", ".join(sorted(ALLOWED_MEDIA_FORMATS))
            raise ValueError(f"Unsupported target_format '{target_format}'. Allowed: {allowed}")
        if max_duration_seconds is not None and (
            not math.isfinite(max_duration_seconds) or max_duration_seconds <= 0
        ):
            raise ValueError("max_duration_seconds must be a positive finite number when provided")

        self.extract_calls.append(media)
        effective_duration = self._duration_seconds
        if (
            max_duration_seconds is not None
            and math.isfinite(effective_duration)
            and effective_duration > 0
        ):
            effective_duration = min(effective_duration, max_duration_seconds + 1.0)
        return ProcessedAudio(
            buffer=self._output_buffer,
            sample_rate=target_sample_rate,
            channels=target_channels,
            format=normalized_format,
            duration_seconds=effective_duration,
        )

    async def probe_duration(self, media: MediaFile) -> float:
        self.probe_calls.append(media)
        return self._probed_duration_seconds
