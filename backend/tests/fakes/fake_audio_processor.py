"""Fake AudioProcessorPort implementation for unit tests."""

from __future__ import annotations

from app.domain.ports.audio_processor import AudioProcessorPort, ProcessedAudio
from app.domain.ports.media_source import MediaFile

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
        self.extract_calls.append(media)
        return ProcessedAudio(
            buffer=self._output_buffer,
            sample_rate=target_sample_rate,
            channels=target_channels,
            format=target_format,
            duration_seconds=self._duration_seconds,
        )

    async def probe_duration(self, media: MediaFile) -> float:
        self.probe_calls.append(media)
        return self._probed_duration_seconds
