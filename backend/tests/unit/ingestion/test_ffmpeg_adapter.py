"""Unit tests for FFmpegAdapter and FakeAudioProcessor."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from app.domain.exceptions import AudioProcessingError, InvalidMediaError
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
    ) -> None:
        self.returncode = returncode
        self._stdout = stdout
        self._stderr = stderr
        self._hang = hang
        self.killed = False

    def kill(self) -> None:
        self.killed = True
        self._hang = False

    async def communicate(self) -> tuple[bytes, bytes]:
        if self._hang:
            await asyncio.sleep(10)
        return self._stdout, self._stderr


def test_fake_audio_processor_satisfies_port() -> None:
    processor = FakeAudioProcessor(duration_seconds=20.5)
    media = MediaFile(buffer=b"ID3data", mime_type="audio/mpeg", filename="sample.mp3")

    assert isinstance(processor, AudioProcessorPort)

    processed = asyncio.run(processor.extract_and_normalize(media))
    duration = asyncio.run(processor.probe_duration(media))

    assert processed.sample_rate == 16_000
    assert processed.channels == 1
    assert processed.format == "wav"
    assert processed.duration_seconds == 20.5
    assert duration == 20.5
    assert len(processor.extract_calls) == 1
    assert len(processor.probe_calls) == 1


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
    assert "-ac" in ffmpeg_cmd and ffmpeg_cmd[ffmpeg_cmd.index("-ac") + 1] == "1"
    assert "-ar" in ffmpeg_cmd and ffmpeg_cmd[ffmpeg_cmd.index("-ar") + 1] == "16000"
    assert "-f" in ffmpeg_cmd and ffmpeg_cmd[ffmpeg_cmd.index("-f") + 1] == "wav"

    assert result.buffer == b"RIFF\x24\x00\x00\x00WAVEfmt "
    assert result.sample_rate == 16_000
    assert result.channels == 1
    assert result.format == "wav"
    assert result.duration_seconds == 14.75


def test_ffmpeg_adapter_probe_duration_parses_float(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        return _FakeProcess(returncode=0, stdout=b"123.456\n")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    adapter = FFmpegAdapter()
    media = MediaFile(buffer=b"ID3...", mime_type="audio/mpeg", filename="audio.mp3")

    duration = asyncio.run(adapter.probe_duration(media))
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

    with pytest.raises(AudioProcessingError, match="Audio processing failed") as exc_info:
        asyncio.run(adapter.extract_and_normalize(media))
    assert exc_info.value.code == "AUDIO_PROCESSING_ERROR"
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
        asyncio.run(adapter.probe_duration(media))

    assert len(spawned) == 1
    assert spawned[0].killed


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


@pytest.mark.parametrize("raw_output", [b"N/A\n", b"nan\n", b"inf\n", b"-inf\n", b"-5.0\n", b""])
def test_ffmpeg_adapter_probe_duration_rejects_invalid_output(
    monkeypatch: pytest.MonkeyPatch, raw_output: bytes
) -> None:
    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        return _FakeProcess(returncode=0, stdout=raw_output)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    adapter = FFmpegAdapter()
    media = MediaFile(buffer=b"ID3...", mime_type="audio/mpeg", filename="audio.mp3")

    with pytest.raises(AudioProcessingError, match="Unable to read media duration"):
        asyncio.run(adapter.probe_duration(media))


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
        task = asyncio.create_task(adapter.probe_duration(media))
        await started.wait()
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run_and_cancel())
    assert len(spawned) == 1
    assert spawned[0].killed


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
        if args[0] == "ffprobe" and "-select_streams" in args:
            return _FakeProcess(returncode=0, stdout=b"audio\n")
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
    assert ffmpeg_cmd[ffmpeg_cmd.index("-t") + 1] == "901.0"


@pytest.mark.parametrize("unsafe_name", ["clip.mp4\x00evil", "clip.bad ext!", "clip.."])
def test_ffmpeg_adapter_sanitizes_unsafe_filename_suffix(
    monkeypatch: pytest.MonkeyPatch, unsafe_name: str
) -> None:
    async def fake_exec(*args: str, **kwargs: object) -> _FakeProcess:
        return _FakeProcess(returncode=0, stdout=b"15.0\n")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    adapter = FFmpegAdapter()
    media = MediaFile(buffer=b"ID3...", mime_type="audio/mpeg", filename=unsafe_name)

    assert asyncio.run(adapter.probe_duration(media)) == pytest.approx(15.0)


@pytest.mark.parametrize("bad_format", ["../evil", "wav/../../x", "wav;rm", ""])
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
        asyncio.run(adapter.probe_duration(media))
