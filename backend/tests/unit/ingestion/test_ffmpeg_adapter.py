"""Unit tests for FFmpegAdapter and FakeAudioProcessor."""

from __future__ import annotations

import asyncio
import io
import json
import logging
import math
import re
import shutil
import struct
import subprocess
import tempfile
import threading
import wave
from pathlib import Path

import pytest

from app.domain.exceptions import (
    AudioProcessingError,
    AudioProcessorBusyError,
    InvalidMediaError,
    MediaDurationExceededError,
    MediaUndecodableError,
    UnsupportedMediaFormatError,
)
from app.domain.ports.audio_processor import AudioProcessorPort
from app.domain.ports.media_source import MediaFile
from app.infrastructure.adapters.ffmpeg_adapter import FFmpegAdapter
from tests.fakes.fake_audio_processor import FakeAudioProcessor


class _FakeProcess:
    def __init__(
        self,
        returncode: int,
        stdout: bytes = b"",
        stderr: bytes = b"",
        *,
        hang: bool = False,
        reap_hang: bool = False,
    ) -> None:
        self.returncode = returncode
        self._stdout = stdout
        self._stderr = stderr
        self._hang = hang
        self._reap_hang = reap_hang
        self.killed = False
        self.waited = False

    def kill(self) -> None:
        self.killed = True
        self._hang = False

    async def wait(self) -> int:
        self.waited = True
        if self._reap_hang:
            await asyncio.sleep(10)
        return self.returncode

    async def communicate(self) -> tuple[bytes, bytes]:
        if self._hang:
            await asyncio.sleep(10)
        return self._stdout, self._stderr


def test_fake_audio_processor_satisfies_port() -> None:
    processor = FakeAudioProcessor(duration_seconds=20.5)
    media = MediaFile(buffer=b"ID3data", mime_type="audio/mpeg", filename="sample.mp3")

    assert isinstance(processor, AudioProcessorPort)

    processed = asyncio.run(processor.extract_and_normalize(media))

    assert processed.sample_rate == 16_000
    assert processed.channels == 1
    assert processed.format == "wav"
    assert processed.duration_seconds == 20.5
    assert len(processor.extract_calls) == 1


def test_audio_processor_port_and_fake_do_not_expose_probe_duration() -> None:
    assert not hasattr(AudioProcessorPort, "probe_duration")
    assert not hasattr(FakeAudioProcessor, "probe_duration")


def test_fake_audio_processor_caps_duration_and_normalizes_format_like_ffmpeg() -> None:
    processor = FakeAudioProcessor(duration_seconds=3600.0)
    media = MediaFile(buffer=b"ID3data", mime_type="audio/mpeg", filename="long.mp3")

    processed = asyncio.run(
        processor.extract_and_normalize(
            media,
            target_format=" .WAV ",
            max_duration_seconds=900.0,
        )
    )

    assert processed.format == "wav"
    assert processed.duration_seconds == 901.0


@pytest.mark.parametrize(
    "kwargs",
    [
        {"target_sample_rate": 0},
        {"target_channels": -1},
        {"target_format": "../evil"},
        {"target_format": ""},
        {"target_format": "ogg"},
        {"max_duration_seconds": 0.0},
        {"max_duration_seconds": float("nan")},
    ],
)
def test_fake_audio_processor_rejects_invalid_extract_args(kwargs: dict[str, object]) -> None:
    processor = FakeAudioProcessor(duration_seconds=20.0)
    media = MediaFile(buffer=b"ID3data", mime_type="audio/mpeg", filename="sample.mp3")

    with pytest.raises(ValueError):
        asyncio.run(processor.extract_and_normalize(media, **kwargs))  # type: ignore[arg-type]


def test_ffmpeg_adapter_extract_and_normalize_invokes_expected_cli(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded_cmds: list[tuple[str, ...]] = []

    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        recorded_cmds.append(args)
        if args[0] == "ffprobe" and "-select_streams" in args:
            return _FakeProcess(returncode=0, stdout=b"audio\n")
        if args[0] == "ffmpeg":
            output_path = Path(args[-1])
            output_path.write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt ")
            return _FakeProcess(returncode=0)
        return _FakeProcess(returncode=0, stdout=b"14.75\n")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    adapter = FFmpegAdapter()
    media = MediaFile(buffer=b"raw-video-bytes", mime_type="video/mp4", filename="clip.mp4")

    result = asyncio.run(adapter.extract_and_normalize(media))

    assert len(recorded_cmds) == 3
    ffmpeg_cmd = recorded_cmds[1]
    assert ffmpeg_cmd[0] == "ffmpeg"
    assert "-nostdin" in ffmpeg_cmd
    assert "-vn" in ffmpeg_cmd
    assert "-map" in ffmpeg_cmd and ffmpeg_cmd[ffmpeg_cmd.index("-map") + 1] == "0:a:0"
    assert "-c:a" in ffmpeg_cmd and ffmpeg_cmd[ffmpeg_cmd.index("-c:a") + 1] == "pcm_s16le"
    assert "-threads" in ffmpeg_cmd and ffmpeg_cmd[ffmpeg_cmd.index("-threads") + 1] == "1"
    assert "-ac" in ffmpeg_cmd and ffmpeg_cmd[ffmpeg_cmd.index("-ac") + 1] == "1"
    assert "-ar" in ffmpeg_cmd and ffmpeg_cmd[ffmpeg_cmd.index("-ar") + 1] == "16000"
    i_idx = ffmpeg_cmd.index("-i")
    assert ffmpeg_cmd.index("-threads") < i_idx
    assert ffmpeg_cmd[i_idx - 4 : i_idx] == ("-protocol_whitelist", "file", "-f", "mov")
    out_flags = ffmpeg_cmd[i_idx + 2 :]
    assert "-f" in out_flags and out_flags[out_flags.index("-f") + 1] == "wav"

    assert result.buffer == b"RIFF\x24\x00\x00\x00WAVEfmt "
    assert result.sample_rate == 16_000
    assert result.channels == 1
    assert result.format == "wav"
    assert result.duration_seconds == 14.75


def test_ffmpeg_adapter_probe_input_audio_duration_parses_float(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        return _FakeProcess(returncode=0, stdout=b"123.456\n")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    adapter = FFmpegAdapter()

    duration = asyncio.run(adapter._probe_input_audio_duration(Path("audio.mp3"), demuxer="mp3"))
    assert duration == pytest.approx(123.456)


def test_ffmpeg_adapter_raises_when_binary_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    async def missing_exec(*args: str, **kwargs: object) -> _FakeProcess:
        raise FileNotFoundError("ffmpeg not found")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", missing_exec)

    adapter = FFmpegAdapter(ffmpeg_bin="missing-ffmpeg")
    media = MediaFile(buffer=b"ID3...", mime_type="audio/mpeg", filename="audio.mp3")

    with pytest.raises(AudioProcessingError, match="unavailable") as exc_info:
        asyncio.run(adapter.extract_and_normalize(media))
    assert exc_info.value.code == "AUDIO_PROCESSING_ERROR"
    assert "missing-ffmpeg" not in str(exc_info.value)


def test_ffmpeg_adapter_raises_on_non_zero_exit_without_leaking_stderr(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def failing_exec(*args: str, **kwargs: object) -> _FakeProcess:
        return _FakeProcess(
            returncode=1,
            stderr=b"/tmp/secret-internal-path/input.mp3: Invalid data found",
        )

    monkeypatch.setattr(asyncio, "create_subprocess_exec", failing_exec)

    adapter = FFmpegAdapter()
    media = MediaFile(buffer=b"corrupt", mime_type="audio/mpeg", filename="bad.mp3")

    with pytest.raises(MediaUndecodableError, match="could not be decoded") as exc_info:
        asyncio.run(adapter.extract_and_normalize(media))
    assert exc_info.value.code == "MEDIA_UNDECODABLE"
    assert "/tmp/secret-internal-path" not in str(exc_info.value)


def test_ffmpeg_adapter_kills_process_on_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    spawned: list[_FakeProcess] = []

    async def hanging_exec(*args: str, **kwargs: object) -> _FakeProcess:
        proc = _FakeProcess(returncode=0, hang=True)
        spawned.append(proc)
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", hanging_exec)

    adapter = FFmpegAdapter(timeout_seconds=0.05)
    media = MediaFile(buffer=b"ID3...", mime_type="audio/mpeg", filename="audio.mp3")

    with pytest.raises(AudioProcessingError, match="timed out"):
        asyncio.run(adapter.extract_and_normalize(media))

    assert len(spawned) == 1
    assert spawned[0].killed
    assert spawned[0].waited


def test_ffmpeg_adapter_rejects_silent_video_without_audio_stream(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded_bins: list[str] = []

    async def silent_probe(*args: str, **kwargs: object) -> _FakeProcess:
        recorded_bins.append(args[0])
        return _FakeProcess(returncode=0, stdout=b"")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", silent_probe)

    adapter = FFmpegAdapter()
    media = MediaFile(buffer=b"silent-mp4", mime_type="video/mp4", filename="silent.mp4")

    with pytest.raises(
        InvalidMediaError, match="no.*audio stream|does not contain an audio stream"
    ) as exc_info:
        asyncio.run(adapter.extract_and_normalize(media))

    assert exc_info.value.code == "INVALID_MEDIA"
    assert recorded_bins == ["ffprobe"]


@pytest.mark.parametrize("bad_timeout", [0.0, -1.0, float("nan"), float("inf"), float("-inf")])
def test_ffmpeg_adapter_rejects_invalid_timeout(bad_timeout: float) -> None:
    with pytest.raises(ValueError, match="timeout_seconds"):
        FFmpegAdapter(timeout_seconds=bad_timeout)


@pytest.mark.parametrize("raw_output", [b"N/A\n", b"nan\n", b"inf\n", b"-inf\n", b"-5.0\n"])
def test_ffmpeg_adapter_probe_input_audio_duration_rejects_invalid_output(
    monkeypatch: pytest.MonkeyPatch, raw_output: bytes
) -> None:
    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        return _FakeProcess(returncode=0, stdout=raw_output)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    adapter = FFmpegAdapter()

    with pytest.raises(MediaUndecodableError, match="Unable to read media duration") as exc_info:
        asyncio.run(adapter._probe_input_audio_duration(Path("audio.mp3"), demuxer="mp3"))
    assert exc_info.value.code == "MEDIA_UNDECODABLE"


def test_ffmpeg_adapter_extract_with_max_duration_rejects_silent_video_without_audio_stream(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded_cmds: list[tuple[str, ...]] = []

    async def silent_exec(*args: str, **kwargs: object) -> _FakeProcess:
        recorded_cmds.append(args)
        return _FakeProcess(returncode=0, stdout=b"")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", silent_exec)
    adapter = FFmpegAdapter()
    media = MediaFile(buffer=b"silent-mp4", mime_type="video/mp4", filename="silent.mp4")

    with pytest.raises(InvalidMediaError, match="does not contain an audio stream") as exc_info:
        asyncio.run(adapter.extract_and_normalize(media, max_duration_seconds=900.0))

    assert exc_info.value.code == "INVALID_MEDIA"
    assert len(recorded_cmds) == 1
    assert "stream=duration" in recorded_cmds[0]


def test_ffmpeg_adapter_propagates_probe_error_after_extract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        if args[0] == "ffprobe" and "-select_streams" in args:
            return _FakeProcess(returncode=0, stdout=b"audio\n")
        if args[0] == "ffmpeg":
            Path(args[-1]).write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt ")
            return _FakeProcess(returncode=0)
        return _FakeProcess(returncode=0, stdout=b"N/A\n")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    adapter = FFmpegAdapter()
    media = MediaFile(buffer=b"raw", mime_type="video/mp4", filename="clip.mp4")

    with pytest.raises(AudioProcessingError, match="Unable to read media duration"):
        asyncio.run(adapter.extract_and_normalize(media))


def test_ffmpeg_adapter_kills_process_on_cancellation(monkeypatch: pytest.MonkeyPatch) -> None:
    spawned: list[_FakeProcess] = []
    started = asyncio.Event()

    async def hanging_exec(*args: str, **kwargs: object) -> _FakeProcess:
        proc = _FakeProcess(returncode=0, hang=True)
        spawned.append(proc)
        started.set()
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", hanging_exec)
    adapter = FFmpegAdapter(timeout_seconds=10.0)
    media = MediaFile(buffer=b"ID3...", mime_type="audio/mpeg", filename="audio.mp3")

    async def run_and_cancel() -> None:
        task = asyncio.create_task(adapter.extract_and_normalize(media))
        await started.wait()
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run_and_cancel())
    assert len(spawned) == 1
    assert spawned[0].killed
    assert spawned[0].waited


def test_ffmpeg_adapter_probes_duration_before_reading_output_bytes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    read_called = False
    original_read_bytes = Path.read_bytes

    def spy_read_bytes(self: Path) -> bytes:
        nonlocal read_called
        if self.name.startswith("output."):
            read_called = True
        return original_read_bytes(self)

    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        if args[0] == "ffprobe" and "-select_streams" in args:
            return _FakeProcess(returncode=0, stdout=b"audio\n")
        if args[0] == "ffmpeg":
            Path(args[-1]).write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt ")
            return _FakeProcess(returncode=0)
        return _FakeProcess(returncode=0, stdout=b"N/A\n")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    monkeypatch.setattr(Path, "read_bytes", spy_read_bytes)

    adapter = FFmpegAdapter()
    media = MediaFile(buffer=b"raw", mime_type="video/mp4", filename="clip.mp4")

    with pytest.raises(AudioProcessingError, match="Unable to read media duration"):
        asyncio.run(adapter.extract_and_normalize(media))

    assert not read_called


def test_ffmpeg_adapter_rejects_empty_output_file(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        if args[0] == "ffprobe" and "-select_streams" in args:
            return _FakeProcess(returncode=0, stdout=b"audio\n")
        if args[0] == "ffmpeg":
            Path(args[-1]).write_bytes(b"")
            return _FakeProcess(returncode=0)
        return _FakeProcess(returncode=0, stdout=b"10.0\n")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    adapter = FFmpegAdapter()
    media = MediaFile(buffer=b"raw", mime_type="video/mp4", filename="clip.mp4")

    with pytest.raises(AudioProcessingError, match="Audio processing failed"):
        asyncio.run(adapter.extract_and_normalize(media))


def test_ffmpeg_adapter_passes_duration_cap_when_max_duration_provided(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded_cmds: list[tuple[str, ...]] = []

    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        recorded_cmds.append(args)
        if args[0] == "ffprobe" and "stream=duration" in args:
            return _FakeProcess(returncode=0, stdout=b"12.0\n")
        if args[0] == "ffmpeg":
            Path(args[-1]).write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt ")
            return _FakeProcess(returncode=0)
        return _FakeProcess(returncode=0, stdout=b"12.0\n")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    adapter = FFmpegAdapter()
    media = MediaFile(buffer=b"raw", mime_type="video/mp4", filename="clip.mp4")

    asyncio.run(adapter.extract_and_normalize(media, max_duration_seconds=900.0))

    ffmpeg_cmd = recorded_cmds[1]
    assert "-t" in ffmpeg_cmd
    assert ffmpeg_cmd[ffmpeg_cmd.index("-t") + 1] == "901.000"


def test_ffmpeg_adapter_fail_fast_rejects_excessive_input_duration_before_ffmpeg(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded_bins: list[str] = []

    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        recorded_bins.append(args[0])
        return _FakeProcess(returncode=0, stdout=b"950.0\n")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    adapter = FFmpegAdapter()
    media = MediaFile(buffer=b"raw", mime_type="video/mp4", filename="long.mp4")

    with pytest.raises(MediaDurationExceededError) as exc_info:
        asyncio.run(adapter.extract_and_normalize(media, max_duration_seconds=900.0))

    assert exc_info.value.code == "MEDIA_DURATION_EXCEEDED"
    assert recorded_bins == ["ffprobe"]


def test_ffmpeg_adapter_rejects_spoofed_output_duration_before_read_bytes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    read_called = False
    orig_read_bytes = Path.read_bytes

    def spy_read_bytes(self: Path) -> bytes:
        nonlocal read_called
        if self.name.startswith("output."):
            read_called = True
        return orig_read_bytes(self)

    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        if args[0] == "ffprobe" and "stream=duration" in args:
            return _FakeProcess(returncode=0, stdout=b"10.0\n")
        if args[0] == "ffmpeg":
            Path(args[-1]).write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt ")
            return _FakeProcess(returncode=0)
        return _FakeProcess(returncode=0, stdout=b"901.0\n")

    monkeypatch.setattr(Path, "read_bytes", spy_read_bytes)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    adapter = FFmpegAdapter()
    media = MediaFile(buffer=b"raw", mime_type="video/mp4", filename="spoofed.mp4")

    with pytest.raises(MediaDurationExceededError):
        asyncio.run(adapter.extract_and_normalize(media, max_duration_seconds=900.0))

    assert not read_called


@pytest.mark.parametrize("unsafe_name", ["clip.mp4\x00evil", "clip.bad ext!", "clip.."])
def test_ffmpeg_adapter_sanitizes_unsafe_filename_suffix(
    monkeypatch: pytest.MonkeyPatch, unsafe_name: str
) -> None:
    recorded_inputs: list[str] = []

    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        if args[0] == "ffprobe" and "stream=codec_type" in args:
            recorded_inputs.append(args[args.index("-i") + 1])
            return _FakeProcess(returncode=0, stdout=b"audio\n")
        if args[0] == "ffmpeg":
            Path(args[-1]).write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt ")
            return _FakeProcess(returncode=0)
        return _FakeProcess(returncode=0, stdout=b"15.0\n")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    adapter = FFmpegAdapter()
    media = MediaFile(buffer=b"ID3...", mime_type="audio/mpeg", filename=unsafe_name)

    result = asyncio.run(adapter.extract_and_normalize(media))
    assert result.duration_seconds == pytest.approx(15.0)
    assert len(recorded_inputs) == 1
    assert recorded_inputs[0].endswith("input.bin")


@pytest.mark.parametrize("bad_format", ["../evil", "wav/../../x", "wav;rm", "", "ogg"])
def test_ffmpeg_adapter_rejects_unsafe_target_format(bad_format: str) -> None:
    adapter = FFmpegAdapter()
    media = MediaFile(buffer=b"ID3...", mime_type="audio/mpeg", filename="a.mp3")

    with pytest.raises(ValueError, match="target_format"):
        asyncio.run(adapter.extract_and_normalize(media, target_format=bad_format))


def test_ffmpeg_adapter_wraps_oserror_on_spawn_as_audio_processing_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def denied_exec(*args: str, **kwargs: object) -> _FakeProcess:
        raise PermissionError("ffmpeg is not executable")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", denied_exec)

    adapter = FFmpegAdapter()
    media = MediaFile(buffer=b"ID3...", mime_type="audio/mpeg", filename="a.mp3")

    with pytest.raises(AudioProcessingError, match="unavailable"):
        asyncio.run(adapter.extract_and_normalize(media))


def test_ffmpeg_adapter_enforces_total_timeout_across_subprocesses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    spawned: list[_FakeProcess] = []

    class _SlowProcess(_FakeProcess):
        def __init__(self, delay: float, stdout: bytes = b"") -> None:
            super().__init__(returncode=0, stdout=stdout)
            self._delay = delay

        async def communicate(self) -> tuple[bytes, bytes]:
            if not self.killed:
                await asyncio.sleep(self._delay)
            return self._stdout, self._stderr

    async def slow_exec(*args: str, **kwargs: object) -> _FakeProcess:
        if args[0] == "ffprobe" and "-select_streams" in args:
            proc = _SlowProcess(delay=0.15, stdout=b"audio\n")
        else:
            proc = _SlowProcess(delay=0.15)
        spawned.append(proc)
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", slow_exec)

    adapter = FFmpegAdapter(timeout_seconds=0.22)
    media = MediaFile(buffer=b"raw", mime_type="video/mp4", filename="clip.mp4")

    with pytest.raises(AudioProcessingError, match="timed out"):
        asyncio.run(adapter.extract_and_normalize(media))

    assert len(spawned) == 2
    assert spawned[1].killed


@pytest.mark.parametrize(
    ("filename", "mime_type", "expected_demuxer"),
    [
        ("sample.mp3", "audio/mpeg", "mp3"),
        ("sample.wav", "audio/wav", "wav"),
        ("sample.mp4", "video/mp4", "mov"),
        ("sample.m4a", "audio/mp4", "mov"),
    ],
)
def test_ffmpeg_adapter_locks_protocol_whitelist_and_demuxer_before_input(
    monkeypatch: pytest.MonkeyPatch,
    filename: str,
    mime_type: str,
    expected_demuxer: str,
) -> None:
    recorded_cmds: list[tuple[str, ...]] = []

    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        recorded_cmds.append(args)
        if args[0] == "ffprobe" and "-select_streams" in args:
            return _FakeProcess(returncode=0, stdout=b"audio\n")
        if args[0] == "ffmpeg":
            Path(args[-1]).write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt ")
            return _FakeProcess(returncode=0)
        return _FakeProcess(returncode=0, stdout=b"12.0\n")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    adapter = FFmpegAdapter()
    media = MediaFile(buffer=b"data", mime_type=mime_type, filename=filename)

    asyncio.run(adapter.extract_and_normalize(media))

    assert len(recorded_cmds) == 3
    for cmd, expected_fmt in (
        (recorded_cmds[0], expected_demuxer),
        (recorded_cmds[1], expected_demuxer),
        (recorded_cmds[2], "wav"),
    ):
        i_idx = cmd.index("-i")
        assert cmd[i_idx - 4 : i_idx] == ("-protocol_whitelist", "file", "-f", expected_fmt)


def test_ffmpeg_adapter_rejects_unknown_input_demuxer(monkeypatch: pytest.MonkeyPatch) -> None:
    called = False

    async def should_not_run(*args: str, **kwargs: object) -> _FakeProcess:
        nonlocal called
        called = True
        return _FakeProcess(returncode=0, stdout=b"10.0\n")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", should_not_run)

    adapter = FFmpegAdapter()
    media = MediaFile(
        buffer=b"#EXTM3U\nhttp://169.254.169.254/latest/meta-data/",
        mime_type="application/vnd.apple.mpegurl",
        filename="playlist.m3u8",
    )

    with pytest.raises(UnsupportedMediaFormatError):
        asyncio.run(adapter.extract_and_normalize(media))

    assert not called


def test_ffmpeg_adapter_limits_concurrency_with_shared_semaphore(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    in_flight = 0
    max_in_flight = 0
    first_started: asyncio.Event | None = None
    allow_first_finish: asyncio.Event | None = None

    class _BarrierProcess(_FakeProcess):
        async def communicate(self) -> tuple[bytes, bytes]:
            nonlocal in_flight, max_in_flight
            in_flight += 1
            max_in_flight = max(max_in_flight, in_flight)
            try:
                assert first_started is not None and allow_first_finish is not None
                if not first_started.is_set():
                    first_started.set()
                    await allow_first_finish.wait()
            finally:
                in_flight -= 1
            return b"audio\n", b""

    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        if args[0] == "ffprobe" and "stream=codec_type" in args:
            return _BarrierProcess(returncode=0)
        if args[0] == "ffmpeg":
            Path(args[-1]).write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt ")
            return _FakeProcess(returncode=0)
        return _FakeProcess(returncode=0, stdout=b"10.0\n")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    async def run_concurrent() -> None:
        nonlocal first_started, allow_first_finish
        first_started = asyncio.Event()
        allow_first_finish = asyncio.Event()
        shared_sem = asyncio.Semaphore(1)
        adapter_a = FFmpegAdapter(semaphore=shared_sem)
        adapter_b = FFmpegAdapter(semaphore=shared_sem)
        media = MediaFile(buffer=b"ID3...", mime_type="audio/mpeg", filename="a.mp3")

        task_a = asyncio.create_task(adapter_a.extract_and_normalize(media))
        await first_started.wait()
        task_b = asyncio.create_task(adapter_b.extract_and_normalize(media))
        await asyncio.sleep(0)
        assert in_flight == 1
        allow_first_finish.set()
        await asyncio.gather(task_a, task_b)

    asyncio.run(run_concurrent())
    assert max_in_flight == 1


@pytest.mark.parametrize("bad_concurrency", [0, -2])
def test_ffmpeg_adapter_rejects_non_positive_max_concurrency(bad_concurrency: int) -> None:
    with pytest.raises(ValueError, match="max_concurrency"):
        FFmpegAdapter(max_concurrency=bad_concurrency)


def test_ffmpeg_adapter_bounds_subprocess_reap_when_wait_hangs(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    spawned: list[_FakeProcess] = []

    async def stuck_exec(*args: str, **kwargs: object) -> _FakeProcess:
        proc = _FakeProcess(returncode=0, hang=True, reap_hang=True)
        spawned.append(proc)
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", stuck_exec)

    adapter = FFmpegAdapter(timeout_seconds=0.05, reap_timeout_seconds=0.05)
    media = MediaFile(buffer=b"ID3...", mime_type="audio/mpeg", filename="a.mp3")

    with (
        caplog.at_level(logging.WARNING, logger="app.infrastructure.adapters.ffmpeg_adapter"),
        pytest.raises(AudioProcessingError, match="timed out"),
    ):
        asyncio.run(adapter.extract_and_normalize(media))

    assert len(spawned) == 1
    assert spawned[0].killed
    assert spawned[0].waited
    assert any("reap" in rec.message.lower() for rec in caplog.records)


def test_ffmpeg_adapter_probe_input_audio_duration_prefers_audio_stream_duration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded_cmds: list[tuple[str, ...]] = []

    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        recorded_cmds.append(args)
        return _FakeProcess(returncode=0, stdout=b"42.25\n")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    adapter = FFmpegAdapter()

    duration = asyncio.run(adapter._probe_input_audio_duration(Path("video.mp4"), demuxer="mov"))

    assert duration == pytest.approx(42.25)
    assert len(recorded_cmds) == 1
    cmd = recorded_cmds[0]
    assert "-select_streams" in cmd and cmd[cmd.index("-select_streams") + 1] == "a:0"
    assert "-show_entries" in cmd and cmd[cmd.index("-show_entries") + 1] == "stream=duration"


def test_ffmpeg_adapter_probe_input_audio_duration_falls_back_to_format_duration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded_cmds: list[tuple[str, ...]] = []

    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        recorded_cmds.append(args)
        if "stream=duration" in args:
            return _FakeProcess(returncode=0, stdout=b"N/A\n")
        return _FakeProcess(returncode=0, stdout=b"48.5\n")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    adapter = FFmpegAdapter()

    duration = asyncio.run(adapter._probe_input_audio_duration(Path("audio.mp3"), demuxer="mp3"))

    assert duration == pytest.approx(48.5)
    assert len(recorded_cmds) == 2
    assert "stream=duration" in recorded_cmds[0]
    assert "format=duration" in recorded_cmds[1]


def test_ffmpeg_adapter_offloads_tempdir_create_and_cleanup_to_thread(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    to_thread_funcs: list[object] = []
    created_dirs: list[Path] = []
    real_to_thread = asyncio.to_thread

    async def spy_to_thread(func: object, /, *args: object, **kwargs: object) -> object:
        to_thread_funcs.append(func)
        result = await real_to_thread(func, *args, **kwargs)  # type: ignore[arg-type]
        if func is tempfile.mkdtemp and isinstance(result, str):
            created_dirs.append(Path(result))
        return result

    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        if args[0] == "ffprobe" and "-select_streams" in args and "stream=codec_type" in args:
            return _FakeProcess(returncode=0, stdout=b"audio\n")
        if args[0] == "ffmpeg":
            Path(args[-1]).write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt ")
            return _FakeProcess(returncode=0)
        return _FakeProcess(returncode=0, stdout=b"12.0\n")

    monkeypatch.setattr(asyncio, "to_thread", spy_to_thread)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    adapter = FFmpegAdapter()
    media = MediaFile(buffer=b"ID3...", mime_type="audio/mpeg", filename="audio.mp3")

    asyncio.run(adapter.extract_and_normalize(media))

    assert to_thread_funcs.count(tempfile.mkdtemp) == 1
    assert to_thread_funcs.count(shutil.rmtree) == 1
    assert len(created_dirs) == 1
    assert all(not d.exists() for d in created_dirs)


def test_ffmpeg_adapter_logs_warning_with_tail_stderr_on_non_zero_exit(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    long_stderr = ("X" * 600 + "TAIL_DECODE_FAILURE").encode()

    async def failing_exec(*args: str, **kwargs: object) -> _FakeProcess:
        return _FakeProcess(returncode=1, stderr=long_stderr)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", failing_exec)

    adapter = FFmpegAdapter()
    media = MediaFile(buffer=b"bad", mime_type="audio/mpeg", filename="bad.mp3")

    with (
        caplog.at_level(logging.WARNING, logger="app.infrastructure.adapters.ffmpeg_adapter"),
        pytest.raises(MediaUndecodableError),
    ):
        asyncio.run(adapter.extract_and_normalize(media))

    warnings = [rec for rec in caplog.records if rec.levelno == logging.WARNING]
    errors = [rec for rec in caplog.records if rec.levelno >= logging.ERROR]
    assert len(warnings) == 1
    assert errors == []
    assert "TAIL_DECODE_FAILURE" in warnings[0].message
    assert "X" * 500 not in warnings[0].message


def test_ffmpeg_adapter_logs_error_on_binary_launch_failure(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def missing_exec(*args: str, **kwargs: object) -> _FakeProcess:
        raise FileNotFoundError("no such file")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", missing_exec)

    adapter = FFmpegAdapter(ffprobe_bin="missing-ffprobe")
    media = MediaFile(buffer=b"ID3...", mime_type="audio/mpeg", filename="a.mp3")

    with (
        caplog.at_level(logging.WARNING, logger="app.infrastructure.adapters.ffmpeg_adapter"),
        pytest.raises(AudioProcessingError),
    ):
        asyncio.run(adapter.extract_and_normalize(media))

    assert any(rec.levelno == logging.ERROR for rec in caplog.records)


def test_ffmpeg_adapter_queue_wait_timeout_raises_busy_503_and_cleans_tempdir(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created_dirs: list[Path] = []
    orig_mkdtemp = tempfile.mkdtemp

    def spy_mkdtemp(*args: object, **kwargs: object) -> str:
        path = orig_mkdtemp(*args, **kwargs)  # type: ignore[arg-type]
        created_dirs.append(Path(path))
        return path

    monkeypatch.setattr(tempfile, "mkdtemp", spy_mkdtemp)

    async def run() -> None:
        sem = asyncio.Semaphore(1)
        await sem.acquire()
        try:
            adapter = FFmpegAdapter(
                timeout_seconds=1.0,
                queue_timeout_seconds=0.05,
                semaphore=sem,
            )
            media = MediaFile(buffer=b"ID3...", mime_type="audio/mpeg", filename="a.mp3")
            with pytest.raises(AudioProcessorBusyError) as exc_info:
                await adapter.extract_and_normalize(media)
            assert exc_info.value.code == "AUDIO_PROCESSOR_BUSY"
        finally:
            sem.release()

    asyncio.run(run())
    assert all(not d.exists() for d in created_dirs)


def test_ffmpeg_adapter_queue_wait_does_not_consume_operation_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        if args[0] == "ffprobe" and "stream=codec_type" in args:
            return _FakeProcess(returncode=0, stdout=b"audio\n")
        if args[0] == "ffmpeg":
            Path(args[-1]).write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt ")
            return _FakeProcess(returncode=0)
        return _FakeProcess(returncode=0, stdout=b"15.0\n")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    async def run() -> float:
        sem = asyncio.Semaphore(1)
        await sem.acquire()

        async def release_later() -> None:
            # Exceeds operation timeout (0.15s) to prove queue wait doesn't eat its budget.
            await asyncio.sleep(0.22)
            sem.release()

        releaser = asyncio.create_task(release_later())
        adapter = FFmpegAdapter(
            timeout_seconds=0.15,
            queue_timeout_seconds=1.0,
            semaphore=sem,
        )
        media = MediaFile(buffer=b"ID3...", mime_type="audio/mpeg", filename="a.mp3")
        try:
            result = await adapter.extract_and_normalize(media)
            return result.duration_seconds
        finally:
            await releaser

    assert asyncio.run(run()) == pytest.approx(15.0)


def test_ffmpeg_adapter_does_not_hold_semaphore_during_disk_io(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    locked_during_write: list[bool] = []
    locked_during_subprocess: list[bool] = []
    locked_during_read: list[bool] = []
    locked_during_rmtree: list[bool] = []
    sem_holder: list[asyncio.Semaphore] = []

    orig_write_bytes = Path.write_bytes
    orig_read_bytes = Path.read_bytes
    orig_rmtree = shutil.rmtree

    def spy_write_bytes(self: Path, data: bytes) -> int:
        if self.name.startswith("input."):
            locked_during_write.append(sem_holder[0].locked())
        return orig_write_bytes(self, data)

    def spy_read_bytes(self: Path) -> bytes:
        if self.name.startswith("output."):
            locked_during_read.append(sem_holder[0].locked())
        return orig_read_bytes(self)

    def spy_rmtree(path: object, *args: object, **kwargs: object) -> None:
        locked_during_rmtree.append(sem_holder[0].locked())
        orig_rmtree(path, *args, **kwargs)  # type: ignore[arg-type]

    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        locked_during_subprocess.append(sem_holder[0].locked())
        if args[0] == "ffprobe" and "stream=codec_type" in args:
            return _FakeProcess(returncode=0, stdout=b"audio\n")
        if args[0] == "ffmpeg":
            Path(args[-1]).write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt ")
            return _FakeProcess(returncode=0)
        return _FakeProcess(returncode=0, stdout=b"12.0\n")

    monkeypatch.setattr(Path, "write_bytes", spy_write_bytes)
    monkeypatch.setattr(Path, "read_bytes", spy_read_bytes)
    monkeypatch.setattr(shutil, "rmtree", spy_rmtree)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    async def run() -> None:
        sem = asyncio.Semaphore(1)
        sem_holder.append(sem)
        adapter = FFmpegAdapter(semaphore=sem)
        media = MediaFile(buffer=b"ID3...", mime_type="audio/mpeg", filename="a.mp3")
        await adapter.extract_and_normalize(media)

    asyncio.run(run())
    assert locked_during_write == [False]
    assert locked_during_subprocess == [True, True, True]
    assert locked_during_read == [False]
    assert locked_during_rmtree == [False]


@pytest.mark.parametrize("signal_code", [-9, -11])
def test_ffmpeg_adapter_signal_termination_logs_error_and_raises_502(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    signal_code: int,
) -> None:
    async def crashed_exec(*args: str, **kwargs: object) -> _FakeProcess:
        return _FakeProcess(returncode=signal_code, stderr=b"Killed")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", crashed_exec)

    adapter = FFmpegAdapter()
    media = MediaFile(buffer=b"ID3...", mime_type="audio/mpeg", filename="a.mp3")

    with (
        caplog.at_level(logging.WARNING, logger="app.infrastructure.adapters.ffmpeg_adapter"),
        pytest.raises(AudioProcessingError, match="Audio processing failed") as exc_info,
    ):
        asyncio.run(adapter.extract_and_normalize(media))

    assert exc_info.value.code == "AUDIO_PROCESSING_ERROR"
    assert any(rec.levelno == logging.ERROR for rec in caplog.records)


def test_ffmpeg_adapter_prunes_closed_contended_event_loops() -> None:
    adapter = FFmpegAdapter(max_concurrency=1)

    async def contend_and_finish() -> asyncio.AbstractEventLoop:
        sem = adapter._get_semaphore()
        await sem.acquire()
        waiter = asyncio.create_task(sem.acquire())
        await asyncio.sleep(0)
        sem.release()
        await waiter
        sem.release()
        return asyncio.get_running_loop()

    closed_loop = asyncio.run(contend_and_finish())
    assert closed_loop.is_closed()

    async def trigger_prune() -> asyncio.AbstractEventLoop:
        adapter._get_semaphore()
        return asyncio.get_running_loop()

    live_loop = asyncio.run(trigger_prune())
    assert closed_loop not in FFmpegAdapter._LOOP_SEMAPHORES
    assert live_loop in FFmpegAdapter._LOOP_SEMAPHORES


def test_ffmpeg_adapter_wraps_temp_io_oserror_as_audio_processing_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def disk_full(*args: object, **kwargs: object) -> str:
        raise OSError("No space left on device")

    monkeypatch.setattr(tempfile, "mkdtemp", disk_full)
    adapter = FFmpegAdapter()
    media = MediaFile(buffer=b"ID3...", mime_type="audio/mpeg", filename="a.mp3")

    with pytest.raises(AudioProcessingError, match="Audio processing failed"):
        asyncio.run(adapter.extract_and_normalize(media))


def test_ffmpeg_adapter_cleans_up_tempdir_when_cancelled_during_mkdtemp(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created_dirs: list[Path] = []
    dir_created = threading.Event()
    allow_return = threading.Event()
    orig_mkdtemp = tempfile.mkdtemp

    def slow_mkdtemp(*args: object, **kwargs: object) -> str:
        path = orig_mkdtemp(*args, **kwargs)  # type: ignore[arg-type]
        created_dirs.append(Path(path))
        dir_created.set()
        allow_return.wait(timeout=2.0)
        return path

    monkeypatch.setattr(tempfile, "mkdtemp", slow_mkdtemp)
    adapter = FFmpegAdapter()
    media = MediaFile(buffer=b"ID3...", mime_type="audio/mpeg", filename="a.mp3")

    async def run() -> None:
        task = asyncio.create_task(adapter.extract_and_normalize(media))
        while not dir_created.is_set():
            await asyncio.sleep(0.005)
        task.cancel()
        allow_return.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        # Give done-callback cleanup a chance to run.
        await asyncio.sleep(0.05)

    asyncio.run(run())
    assert len(created_dirs) == 1
    assert not created_dirs[0].exists()


def test_ffmpeg_adapter_maps_m4a_output_to_ipod_muxer_and_mov_demuxer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded_cmds: list[tuple[str, ...]] = []

    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        recorded_cmds.append(args)
        if args[0] == "ffprobe" and "stream=codec_type" in args:
            return _FakeProcess(returncode=0, stdout=b"audio\n")
        if args[0] == "ffmpeg":
            Path(args[-1]).write_bytes(b"\x00\x00\x00\x18ftypM4A ")
            return _FakeProcess(returncode=0)
        return _FakeProcess(returncode=0, stdout=b"18.0\n")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    adapter = FFmpegAdapter()
    media = MediaFile(buffer=b"ID3...", mime_type="audio/mpeg", filename="a.mp3")

    result = asyncio.run(adapter.extract_and_normalize(media, target_format="m4a"))

    ffmpeg_cmd = recorded_cmds[1]
    out_probe_cmd = recorded_cmds[2]
    i_idx = ffmpeg_cmd.index("-i")
    out_flags = ffmpeg_cmd[i_idx + 2 :]
    assert "-f" in out_flags and out_flags[out_flags.index("-f") + 1] == "ipod"
    assert "-threads" in out_flags and out_flags[out_flags.index("-threads") + 1] == "1"
    assert "-c:a" not in out_flags
    probe_i_idx = out_probe_cmd.index("-i")
    assert out_probe_cmd[probe_i_idx - 4 : probe_i_idx] == (
        "-protocol_whitelist",
        "file",
        "-f",
        "mov",
    )
    assert result.format == "m4a"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"queue_timeout_seconds": 0.0},
        {"queue_timeout_seconds": float("nan")},
        {"reap_timeout_seconds": -1.0},
        {"reap_timeout_seconds": float("inf")},
    ],
)
def test_ffmpeg_adapter_rejects_invalid_constructor_timeouts(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        FFmpegAdapter(**kwargs)  # type: ignore[arg-type]


def test_ffmpeg_adapter_rejects_both_semaphore_and_factory() -> None:
    with pytest.raises(ValueError, match="semaphore"):
        FFmpegAdapter(
            semaphore=asyncio.Semaphore(1),
            semaphore_factory=lambda: asyncio.Semaphore(1),
        )


def test_ffmpeg_adapter_cancellation_while_waiting_for_semaphore_does_not_leak_permit() -> None:
    async def run() -> None:
        sem = asyncio.Semaphore(1)
        await sem.acquire()
        adapter = FFmpegAdapter(semaphore=sem, queue_timeout_seconds=10.0)
        media = MediaFile(buffer=b"ID3...", mime_type="audio/mpeg", filename="a.mp3")
        task = asyncio.create_task(adapter.extract_and_normalize(media))
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        sem.release()
        assert not sem.locked()
        await sem.acquire()
        sem.release()

    asyncio.run(run())


def test_ffmpeg_adapter_signal_termination_in_ffprobe_raises_502(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def killed_exec(*args: str, **kwargs: object) -> _FakeProcess:
        return _FakeProcess(returncode=-9, stderr=b"Killed")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", killed_exec)
    adapter = FFmpegAdapter()
    media = MediaFile(buffer=b"ID3...", mime_type="audio/mpeg", filename="a.mp3")

    with pytest.raises(AudioProcessingError) as exc_info:
        asyncio.run(adapter.extract_and_normalize(media, max_duration_seconds=900.0))
    assert exc_info.value.code == "AUDIO_PROCESSING_ERROR"


@pytest.mark.parametrize("max_duration", [None, 900.0])
def test_ffmpeg_adapter_rejects_zero_duration_output(
    monkeypatch: pytest.MonkeyPatch,
    max_duration: float | None,
) -> None:
    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        if args[0] == "ffprobe" and "stream=codec_type" in args:
            return _FakeProcess(returncode=0, stdout=b"audio\n")
        if args[0] == "ffprobe" and "stream=duration" in args:
            return _FakeProcess(returncode=0, stdout=b"N/A\n")
        if args[0] == "ffprobe" and "format=duration" in args:
            # First format=duration probe is input (N/A when max_duration set); output probe is 0.0
            if Path(args[-1]).name.startswith("output."):
                return _FakeProcess(returncode=0, stdout=b"0.0\n")
            return _FakeProcess(returncode=0, stdout=b"N/A\n")
        if args[0] == "ffmpeg":
            # Valid 44-byte empty WAV header (non-empty file, 0 decoded samples)
            Path(args[-1]).write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 28)
            return _FakeProcess(returncode=0)
        raise AssertionError(f"Unexpected command: {args}")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    adapter = FFmpegAdapter()
    media = MediaFile(buffer=b"raw", mime_type="audio/mpeg", filename="empty_audio.mp3")

    with pytest.raises(InvalidMediaError, match="positive") as exc_info:
        asyncio.run(adapter.extract_and_normalize(media, max_duration_seconds=max_duration))
    assert exc_info.value.code == "INVALID_MEDIA"


def test_loop_semaphore_registry_is_thread_safe_and_aba_safe() -> None:
    from app.infrastructure.adapters.ffmpeg_adapter import LoopSemaphoreRegistry

    registry = LoopSemaphoreRegistry()
    assert hasattr(registry, "_lock")

    class _FakeLiveLoop:
        def is_closed(self) -> bool:
            return False

    live_loop = _FakeLiveLoop()
    target_key = 424242

    class _RacyClosedLoop:
        def is_closed(self) -> bool:
            # Simulate another thread replacing the reused loop_id with a new live loop
            registry._entries[target_key] = (live_loop, {2: asyncio.Semaphore(2)})  # type: ignore[assignment]
            return True

    racy_loop = _RacyClosedLoop()
    registry._entries[target_key] = (racy_loop, {2: asyncio.Semaphore(2)})  # type: ignore[assignment]

    registry.prune_closed()
    assert target_key in registry._entries
    assert registry._entries[target_key][0] is live_loop

    # Concurrent multi-threaded access across independent event loops
    errors: list[BaseException] = []

    def worker() -> None:
        try:

            async def use_loop() -> None:
                sem1 = registry.get(2)
                sem2 = registry.get(2)
                assert sem1 is sem2
                registry.prune_closed()

            for _ in range(10):
                asyncio.run(use_loop())
        except BaseException as exc:  # pragma: no cover - asserted empty below
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10.0)
        assert not t.is_alive()

    assert errors == []


def test_ffmpeg_adapter_cleans_up_tempdir_when_cancelled_during_write_bytes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created_dirs: list[Path] = []
    file_opened = threading.Event()
    allow_close = threading.Event()
    orig_mkdtemp = tempfile.mkdtemp
    orig_write_bytes = Path.write_bytes

    def track_mkdtemp(*args: object, **kwargs: object) -> str:
        path = orig_mkdtemp(*args, **kwargs)  # type: ignore[arg-type]
        created_dirs.append(Path(path))
        return path

    def slow_write_bytes(self: Path, data: bytes) -> int:
        if self.name.startswith("input."):
            with self.open("wb") as handle:
                handle.write(data)
                handle.flush()
                file_opened.set()
                allow_close.wait(timeout=2.0)
            return len(data)
        return orig_write_bytes(self, data)

    monkeypatch.setattr(tempfile, "mkdtemp", track_mkdtemp)
    monkeypatch.setattr(Path, "write_bytes", slow_write_bytes)

    adapter = FFmpegAdapter()
    media = MediaFile(buffer=b"ID3...", mime_type="audio/mpeg", filename="a.mp3")

    async def run() -> None:
        task = asyncio.create_task(adapter.extract_and_normalize(media))
        while not file_opened.is_set():
            await asyncio.sleep(0.005)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        # Release the open file handle AFTER task's finally block has already run
        allow_close.set()
        for _ in range(100):
            if created_dirs and not created_dirs[0].exists():
                break
            await asyncio.sleep(0.01)

    asyncio.run(run())
    assert len(created_dirs) == 1
    assert not created_dirs[0].exists()


def test_ffmpeg_adapter_cleans_up_tempdir_when_cancelled_during_read_bytes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created_dirs: list[Path] = []
    file_opened = threading.Event()
    allow_close = threading.Event()
    orig_mkdtemp = tempfile.mkdtemp
    orig_read_bytes = Path.read_bytes

    def track_mkdtemp(*args: object, **kwargs: object) -> str:
        path = orig_mkdtemp(*args, **kwargs)  # type: ignore[arg-type]
        created_dirs.append(Path(path))
        return path

    def slow_read_bytes(self: Path) -> bytes:
        if self.name.startswith("output."):
            with self.open("rb") as handle:
                data = handle.read()
                file_opened.set()
                allow_close.wait(timeout=2.0)
            return data
        return orig_read_bytes(self)

    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        if args[0] == "ffprobe" and "stream=codec_type" in args:
            return _FakeProcess(returncode=0, stdout=b"audio\n")
        if args[0] == "ffmpeg":
            Path(args[-1]).write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt ")
            return _FakeProcess(returncode=0)
        return _FakeProcess(returncode=0, stdout=b"12.0\n")

    monkeypatch.setattr(tempfile, "mkdtemp", track_mkdtemp)
    monkeypatch.setattr(Path, "read_bytes", slow_read_bytes)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    adapter = FFmpegAdapter()
    media = MediaFile(buffer=b"ID3...", mime_type="audio/mpeg", filename="a.mp3")

    async def run() -> None:
        task = asyncio.create_task(adapter.extract_and_normalize(media))
        while not file_opened.is_set():
            await asyncio.sleep(0.005)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        # Release the open file handle AFTER task's finally block has already run
        allow_close.set()
        for _ in range(100):
            if created_dirs and not created_dirs[0].exists():
                break
            await asyncio.sleep(0.01)

    asyncio.run(run())
    assert len(created_dirs) == 1
    assert not created_dirs[0].exists()


def test_ffmpeg_adapter_falls_back_to_ffmpeg_when_input_duration_is_unknown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded_cmds: list[tuple[str, ...]] = []

    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        recorded_cmds.append(args)
        if args[0] == "ffprobe" and "stream=duration" in args:
            return _FakeProcess(returncode=0, stdout=b"N/A\n")
        if args[0] == "ffprobe" and "format=duration" in args:
            if Path(args[-1]).name.startswith("output."):
                return _FakeProcess(returncode=0, stdout=b"12.5\n")
            return _FakeProcess(returncode=0, stdout=b"N/A\n")
        if args[0] == "ffmpeg":
            Path(args[-1]).write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt ")
            return _FakeProcess(returncode=0)
        raise AssertionError(f"Unexpected command: {args}")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    adapter = FFmpegAdapter()
    media = MediaFile(buffer=b"raw", mime_type="audio/mpeg", filename="streamed.mp3")

    result = asyncio.run(adapter.extract_and_normalize(media, max_duration_seconds=900.0))

    assert result.duration_seconds == 12.5
    assert [cmd[0] for cmd in recorded_cmds] == ["ffprobe", "ffprobe", "ffmpeg", "ffprobe"]
    ffmpeg_cmd = recorded_cmds[2]
    assert ffmpeg_cmd[ffmpeg_cmd.index("-t") + 1] == "901.000"


def test_ffmpeg_adapter_rejects_zero_input_duration_before_ffmpeg(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded_bins: list[str] = []

    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        recorded_bins.append(args[0])
        return _FakeProcess(returncode=0, stdout=b"0.0\n")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    adapter = FFmpegAdapter()
    media = MediaFile(buffer=b"raw", mime_type="audio/mpeg", filename="zero.mp3")

    with pytest.raises(InvalidMediaError, match="positive") as exc_info:
        asyncio.run(adapter.extract_and_normalize(media, max_duration_seconds=900.0))

    assert exc_info.value.code == "INVALID_MEDIA"
    assert recorded_bins == ["ffprobe"]


def test_ffmpeg_adapter_raises_502_when_ffmpeg_produces_no_output_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        if args[0] == "ffprobe" and "stream=codec_type" in args:
            return _FakeProcess(returncode=0, stdout=b"audio\n")
        if args[0] == "ffmpeg":
            # Succeeds without writing output file
            return _FakeProcess(returncode=0)
        raise AssertionError(f"Unexpected command: {args}")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    adapter = FFmpegAdapter()
    media = MediaFile(buffer=b"raw", mime_type="audio/mpeg", filename="missing_out.mp3")

    with pytest.raises(AudioProcessingError, match="Audio processing failed") as exc_info:
        asyncio.run(adapter.extract_and_normalize(media))
    assert exc_info.value.code == "AUDIO_PROCESSING_ERROR"


@pytest.mark.parametrize(
    ("stream_stdout", "format_stdout"),
    [
        (b"nan\n", b"N/A\n"),
        (b"inf\n", b"N/A\n"),
        (b"-5.0\n", b"N/A\n"),
        (b"N/A\n", b"nan\n"),
        (b"N/A\n", b"inf\n"),
        (b"N/A\n", b"-5.0\n"),
    ],
)
def test_ffmpeg_adapter_fail_fast_rejects_malformed_duration_even_when_unknown_allowed(
    monkeypatch: pytest.MonkeyPatch,
    stream_stdout: bytes,
    format_stdout: bytes,
) -> None:
    recorded_bins: list[str] = []

    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        recorded_bins.append(args[0])
        if args[0] == "ffprobe" and "stream=duration" in args:
            return _FakeProcess(returncode=0, stdout=stream_stdout)
        if args[0] == "ffprobe" and "format=duration" in args:
            return _FakeProcess(returncode=0, stdout=format_stdout)
        raise AssertionError(f"FFmpeg should not be invoked for malformed duration: {args}")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    adapter = FFmpegAdapter()
    media = MediaFile(buffer=b"raw", mime_type="audio/mpeg", filename="corrupt.mp3")

    with pytest.raises(MediaUndecodableError, match="Unable to read media duration") as exc_info:
        asyncio.run(adapter.extract_and_normalize(media, max_duration_seconds=900.0))

    assert exc_info.value.code == "MEDIA_UNDECODABLE"
    assert "ffmpeg" not in recorded_bins


def test_ffmpeg_adapter_tracks_reap_task_on_double_cancellation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.infrastructure.adapters import ffmpeg_adapter as ffmpeg_mod

    started = asyncio.Event()
    reaping = asyncio.Event()
    allow_reap_finish = asyncio.Event()

    class _SlowReapProcess(_FakeProcess):
        async def wait(self) -> int:
            self.waited = True
            reaping.set()
            await allow_reap_finish.wait()
            self.returncode = -9
            return -9

    proc = _SlowReapProcess(returncode=0, hang=True)

    async def slow_reap_exec(*args: str, **kwargs: object) -> _FakeProcess:
        started.set()
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", slow_reap_exec)
    adapter = FFmpegAdapter(timeout_seconds=10.0, reap_timeout_seconds=5.0)
    media = MediaFile(buffer=b"ID3...", mime_type="audio/mpeg", filename="a.mp3")

    async def run() -> None:
        task = asyncio.create_task(adapter.extract_and_normalize(media))
        await started.wait()
        await asyncio.sleep(0)
        # First cancel enters _wait_for_exit under asyncio.shield
        task.cancel()
        await reaping.wait()
        # Second cancel interrupts shield; reap task must remain strongly referenced
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert len(ffmpeg_mod._BACKGROUND_CLEANUP_TASKS) >= 1
        allow_reap_finish.set()
        await asyncio.sleep(0.02)
        assert len(ffmpeg_mod._BACKGROUND_CLEANUP_TASKS) == 0

    asyncio.run(run())
    assert proc.killed
    assert proc.waited


def test_ffmpeg_adapter_independent_instances_share_process_wide_max_concurrency(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first_entered = asyncio.Event()
    release_first = asyncio.Event()

    class _BlockingProcess(_FakeProcess):
        async def communicate(self) -> tuple[bytes, bytes]:
            first_entered.set()
            await release_first.wait()
            return self._stdout, self._stderr

    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        if args[0] == "ffprobe" and "stream=codec_type" in args:
            return _BlockingProcess(returncode=0, stdout=b"audio\n")
        if args[0] == "ffmpeg":
            Path(args[-1]).write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt ")
            return _FakeProcess(returncode=0)
        return _FakeProcess(returncode=0, stdout=b"5.0\n")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    async def run() -> None:
        adapter_a = FFmpegAdapter(max_concurrency=1, queue_timeout_seconds=0.05)
        adapter_b = FFmpegAdapter(max_concurrency=1, queue_timeout_seconds=0.05)
        assert adapter_a._get_semaphore() is adapter_b._get_semaphore()

        media = MediaFile(buffer=b"ID3...", mime_type="audio/mpeg", filename="a.mp3")
        task_a = asyncio.create_task(adapter_a.extract_and_normalize(media))
        await first_entered.wait()

        with pytest.raises(AudioProcessorBusyError) as exc_info:
            await adapter_b.extract_and_normalize(media)
        assert exc_info.value.code == "AUDIO_PROCESSOR_BUSY"

        release_first.set()
        result = await task_a
        assert result.duration_seconds == 5.0

    asyncio.run(run())


def _make_pcm_wav(
    duration_seconds: float,
    *,
    sample_rate: int = 44_100,
    channels: int = 2,
    freq_hz: float = 440.0,
) -> bytes:
    """Synthesize a valid uncompressed 16-bit PCM WAV byte buffer using stdlib only."""
    n_frames = int(duration_seconds * sample_rate)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav_file:
        wav_file.setnchannels(channels)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        frames = bytearray()
        for i in range(n_frames):
            sample = int(16_000 * math.sin(2.0 * math.pi * freq_hz * i / sample_rate))
            frames.extend(struct.pack("<h", sample) * channels)
        wav_file.writeframes(bytes(frames))
    return buf.getvalue()


_HAS_REAL_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


def _generate_media_with_ffmpeg(tmp_path: Path, filename: str, ffmpeg_args: list[str]) -> bytes:
    """Synthesize a real media container fixture using the installed ffmpeg binary."""
    out_path = tmp_path / filename
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            *ffmpeg_args,
            str(out_path),
        ],
        check=True,
        capture_output=True,
    )
    return out_path.read_bytes()


@pytest.mark.skipif(not _HAS_REAL_FFMPEG, reason="ffmpeg/ffprobe binaries are not installed")
def test_real_ffmpeg_extracts_and_normalizes_wav_to_16khz_mono() -> None:
    wav_bytes = _make_pcm_wav(0.5, sample_rate=44_100, channels=2)
    media = MediaFile(buffer=wav_bytes, mime_type="audio/wav", filename="tone.wav")
    adapter = FFmpegAdapter()

    result = asyncio.run(
        adapter.extract_and_normalize(
            media,
            target_sample_rate=16_000,
            target_channels=1,
            target_format="wav",
            max_duration_seconds=10.0,
        )
    )

    assert result.format == "wav"
    assert result.sample_rate == 16_000
    assert result.channels == 1
    assert result.duration_seconds == pytest.approx(0.5, abs=0.05)
    with wave.open(io.BytesIO(result.buffer), "rb") as out_wav:
        assert out_wav.getnchannels() == 1
        assert out_wav.getframerate() == 16_000
        assert out_wav.getsampwidth() == 2
        assert out_wav.getnframes() > 0


@pytest.mark.skipif(not _HAS_REAL_FFMPEG, reason="ffmpeg/ffprobe binaries are not installed")
@pytest.mark.parametrize(
    ("filename", "mime_type", "ffmpeg_args"),
    [
        (
            "sample.mp3",
            "audio/mpeg",
            ["-f", "lavfi", "-i", "sine=frequency=440:duration=0.5:sample_rate=44100", "-ac", "2"],
        ),
        (
            "sample.mp4",
            "video/mp4",
            [
                "-f",
                "lavfi",
                "-i",
                "testsrc=duration=0.5:size=64x64:rate=10",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:duration=0.5:sample_rate=44100",
                "-c:v",
                "mpeg4",
                "-c:a",
                "aac",
                "-shortest",
            ],
        ),
        (
            "sample.m4a",
            "audio/mp4",
            [
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:duration=0.5:sample_rate=44100",
                "-c:a",
                "aac",
                "-f",
                "ipod",
            ],
        ),
    ],
)
def test_real_ffmpeg_extracts_and_normalizes_supported_containers(
    tmp_path: Path,
    filename: str,
    mime_type: str,
    ffmpeg_args: list[str],
) -> None:
    payload = _generate_media_with_ffmpeg(tmp_path, filename, ffmpeg_args)
    media = MediaFile(buffer=payload, mime_type=mime_type, filename=filename)
    adapter = FFmpegAdapter()

    result = asyncio.run(
        adapter.extract_and_normalize(
            media,
            target_sample_rate=16_000,
            target_channels=1,
            target_format="wav",
            max_duration_seconds=10.0,
        )
    )

    assert result.format == "wav"
    assert result.sample_rate == 16_000
    assert result.channels == 1
    assert result.duration_seconds == pytest.approx(0.5, abs=0.15)
    with wave.open(io.BytesIO(result.buffer), "rb") as out_wav:
        assert out_wav.getnchannels() == 1
        assert out_wav.getframerate() == 16_000
        assert out_wav.getsampwidth() == 2
        assert out_wav.getnframes() > 0


@pytest.mark.skipif(not _HAS_REAL_FFMPEG, reason="ffmpeg/ffprobe binaries are not installed")
def test_real_ffmpeg_outputs_m4a_using_ipod_muxer(tmp_path: Path) -> None:
    wav_bytes = _make_pcm_wav(0.5, sample_rate=44_100, channels=2)
    media = MediaFile(buffer=wav_bytes, mime_type="audio/wav", filename="tone.wav")
    adapter = FFmpegAdapter()

    result = asyncio.run(
        adapter.extract_and_normalize(
            media,
            target_sample_rate=16_000,
            target_channels=1,
            target_format="m4a",
            max_duration_seconds=10.0,
        )
    )

    assert result.format == "m4a"
    assert result.sample_rate == 16_000
    assert result.channels == 1
    assert result.duration_seconds == pytest.approx(0.5, abs=0.15)
    assert b"ftyp" in result.buffer[:16]

    out_path = tmp_path / "verified.m4a"
    out_path.write_bytes(result.buffer)
    probe = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=codec_type,sample_rate,channels",
            "-of",
            "json",
            str(out_path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    stream = json.loads(probe.stdout)["streams"][0]
    assert stream["codec_type"] == "audio"
    assert int(stream["sample_rate"]) == 16_000
    assert int(stream["channels"]) == 1


@pytest.mark.skipif(not _HAS_REAL_FFMPEG, reason="ffmpeg/ffprobe binaries are not installed")
@pytest.mark.parametrize("max_duration_seconds", [10.0, None])
def test_real_ffmpeg_rejects_silent_video_without_audio_stream(
    tmp_path: Path, max_duration_seconds: float | None
) -> None:
    silent_mp4 = _generate_media_with_ffmpeg(
        tmp_path,
        "silent.mp4",
        ["-f", "lavfi", "-i", "testsrc=duration=0.5:size=64x64:rate=10", "-c:v", "mpeg4", "-an"],
    )
    media = MediaFile(buffer=silent_mp4, mime_type="video/mp4", filename="silent.mp4")
    adapter = FFmpegAdapter()

    with pytest.raises(InvalidMediaError, match="does not contain an audio stream") as exc_info:
        asyncio.run(adapter.extract_and_normalize(media, max_duration_seconds=max_duration_seconds))

    assert exc_info.value.code == "INVALID_MEDIA"


@pytest.mark.skipif(not _HAS_REAL_FFMPEG, reason="ffmpeg/ffprobe binaries are not installed")
def test_real_ffmpeg_extracts_without_max_duration_cap(tmp_path: Path) -> None:
    mp3_bytes = _generate_media_with_ffmpeg(
        tmp_path,
        "uncapped.mp3",
        ["-f", "lavfi", "-i", "sine=frequency=440:duration=0.5:sample_rate=44100"],
    )
    media = MediaFile(buffer=mp3_bytes, mime_type="audio/mpeg", filename="uncapped.mp3")
    adapter = FFmpegAdapter()

    result = asyncio.run(adapter.extract_and_normalize(media, max_duration_seconds=None))

    assert result.format == "wav"
    assert result.duration_seconds == pytest.approx(0.5, abs=0.15)
    with wave.open(io.BytesIO(result.buffer), "rb") as out_wav:
        assert out_wav.getnchannels() == 1
        assert out_wav.getframerate() == 16_000
        assert out_wav.getsampwidth() == 2


@pytest.mark.skipif(not _HAS_REAL_FFMPEG, reason="ffmpeg/ffprobe binaries are not installed")
def test_real_ffmpeg_rejects_corrupt_wav_with_media_undecodable_error() -> None:
    media = MediaFile(buffer=b"not-a-valid-wav-file", mime_type="audio/wav", filename="bad.wav")
    adapter = FFmpegAdapter()

    with pytest.raises(MediaUndecodableError) as exc_info:
        asyncio.run(adapter.extract_and_normalize(media, max_duration_seconds=10.0))

    assert exc_info.value.code == "MEDIA_UNDECODABLE"


@pytest.mark.skipif(not _HAS_REAL_FFMPEG, reason="ffmpeg/ffprobe binaries are not installed")
def test_real_ffmpeg_rejects_wav_exceeding_max_duration() -> None:
    wav_bytes = _make_pcm_wav(1.5, sample_rate=16_000, channels=1)
    media = MediaFile(buffer=wav_bytes, mime_type="audio/wav", filename="long.wav")
    adapter = FFmpegAdapter()

    with pytest.raises(MediaDurationExceededError) as exc_info:
        asyncio.run(adapter.extract_and_normalize(media, max_duration_seconds=0.5))

    assert exc_info.value.code == "MEDIA_DURATION_EXCEEDED"


@pytest.mark.skipif(not _HAS_REAL_FFMPEG, reason="ffmpeg/ffprobe binaries are not installed")
def test_real_ffmpeg_overflow_sentinel_rejects_when_input_duration_is_unknown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wav_bytes = _make_pcm_wav(3.0, sample_rate=16_000, channels=1)
    media = MediaFile(buffer=wav_bytes, mime_type="audio/wav", filename="unknown_duration.wav")
    adapter = FFmpegAdapter()

    async def unknown_input_duration(*args: object, **kwargs: object) -> None:
        return None

    monkeypatch.setattr(adapter, "_probe_input_audio_duration", unknown_input_duration)

    with pytest.raises(MediaDurationExceededError) as exc_info:
        asyncio.run(adapter.extract_and_normalize(media, max_duration_seconds=0.5))

    assert exc_info.value.code == "MEDIA_DURATION_EXCEEDED"
    match = re.search(r"Media duration \(([0-9.]+)s\) exceeds limit", str(exc_info.value))
    assert match is not None
    reported_duration = float(match.group(1))
    # Proves ffmpeg stopped at the -t (0.5 + 1.0 = 1.500s) overflow sentinel
    # instead of decoding the full 3.0s input.
    assert reported_duration == pytest.approx(1.5, abs=0.1)
