"""WhisperTranscriber: the faster-whisper adapter behind TranscriberPort.

Unit tests hand it a fake model and a fake decoder, so they need neither the
library nor a model download. The real-model test at the bottom is skipped
unless RUN_WHISPER_TESTS=1 (and faster-whisper is installed).
"""

import math
import os
import shutil
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path

import pytest

from app.domain.exceptions import TranscriptionFailedError
from app.domain.ports.media_source import MediaFile
from app.domain.ports.transcriber import (
    TranscriberPort,
    TranscriptionOptions,
    TranscriptSegment,
    TranscriptWord,
)
from app.infrastructure.ai.fake_transcriber import FakeTranscriber
from app.infrastructure.ai.transcriber_factory import build_base_transcriber
from app.infrastructure.ai.whisper_transcriber import WhisperTranscriber, check_first_audio_stream
from app.infrastructure.config.settings import Settings

AUDIO = MediaFile(buffer=b"RIFF-fake", mime_type="audio/wav", filename="a.wav")
DECODED = [0.0, 0.1, 0.2]  # stands in for the float32 samples faster-whisper decodes


@dataclass
class W:
    word: str
    start: float
    end: float


@dataclass
class Seg:
    text: str
    start: float
    end: float
    words: list[W] | None = None  # None when faster-whisper was not asked for words


@dataclass
class Info:
    language: str
    duration: float


class FakeModel:
    def __init__(self, segments: list[Seg], language: str = "en", duration: float = 5.0) -> None:
        self.segments = segments
        self.info = Info(language, duration)
        self.calls: list[dict] = []

    def transcribe(self, audio, **kwargs):  # type: ignore[no-untyped-def]
        self.calls.append({"audio": audio, **kwargs})
        # Like faster-whisper: a lazy generator, the work happens while iterating.
        return (s for s in self.segments), self.info


def adapter(model: FakeModel, **kwargs) -> WhisperTranscriber:  # type: ignore[no-untyped-def]
    loads: list[str] = []

    def load(size: str) -> FakeModel:
        loads.append(size)
        return model

    # FakeModel has no language list of its own, so give one.
    kwargs.setdefault("supported_languages", {"en", "vi"})
    transcriber = WhisperTranscriber(
        "tiny", model_loader=load, audio_decoder=lambda data: DECODED, **kwargs
    )
    transcriber.loads = loads  # type: ignore[attr-defined]
    return transcriber


async def test_segments_come_back_in_seconds_with_trimmed_text() -> None:
    model = FakeModel([Seg(" Hello there. ", 0.0, 1.5), Seg(" How are you?", 1.5, 3.0)])

    result = await adapter(model).transcribe(AUDIO, TranscriptionOptions(language="en"))

    assert isinstance(adapter(model), TranscriberPort)
    assert result.segments == [
        TranscriptSegment("Hello there.", 0.0, 1.5),
        TranscriptSegment("How are you?", 1.5, 3.0),
    ]
    assert (result.text, result.language, result.duration_seconds) == (
        "Hello there. How are you?",
        "en",
        5.0,
    )


async def test_language_and_vad_reach_the_model() -> None:
    model = FakeModel([Seg("Xin chào.", 0.0, 1.0)], language="vi")

    await adapter(model).transcribe(AUDIO, TranscriptionOptions(language="vi"))

    call = model.calls[0]
    assert call["audio"] is DECODED
    assert (call["language"], call["vad_filter"]) == ("vi", True)


async def test_without_options_the_language_is_detected() -> None:
    model = FakeModel([Seg("Hi.", 0.0, 1.0)])

    await adapter(model).transcribe(AUDIO)

    assert model.calls[0]["language"] is None


@pytest.mark.parametrize("language", ["", "   "])
async def test_a_blank_lesson_language_is_detected_not_rejected(language: str) -> None:
    # PR #32: TranscriptionOptions folds a blank language into None at the port, so
    # an empty language column means "detect", not a PERMANENT failure.
    model = FakeModel([Seg("Hi.", 0.0, 1.0)])

    await adapter(model, supported_languages={"en"}).transcribe(
        AUDIO, TranscriptionOptions(language=language)
    )

    assert model.calls[0]["language"] is None


async def test_blank_segments_are_dropped() -> None:
    model = FakeModel([Seg("  ", 0.0, 0.5), Seg("Hi.", 0.5, 1.0)])

    result = await adapter(model).transcribe(AUDIO)

    assert result.segments == [TranscriptSegment("Hi.", 0.5, 1.0)]


async def test_each_word_keeps_its_leading_space_and_its_times() -> None:
    words = [W(" Hello", 0.1, 0.5), W(" there.", 0.5, 1.2)]
    model = FakeModel([Seg(" Hello there.", 0.0, 1.5, words)])

    result = await adapter(model).transcribe(AUDIO)

    assert model.calls[0]["word_timestamps"] is True
    assert result.segments[0].words == (
        TranscriptWord(" Hello", 0.1, 0.5),
        TranscriptWord(" there.", 0.5, 1.2),
    )


async def test_negative_times_become_zero() -> None:
    # A's cache refuses a negative time: one would mean transcribing again every time.
    model = FakeModel([Seg(" Hi.", -0.2, 1.0, [W(" Hi.", -0.2, -0.1)])])

    result = await adapter(model).transcribe(AUDIO)

    assert result.segments == [TranscriptSegment("Hi.", 0.0, 1.0, (TranscriptWord(" Hi.", 0, 0),))]


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
async def test_a_time_that_is_not_a_number_is_not_disguised_as_zero(bad: float) -> None:
    model = FakeModel([Seg(" Hi.", 0.0, 1.0, [W(" Hi.", bad, 1.0)])])

    result = await adapter(model).transcribe(AUDIO)

    assert not math.isfinite(result.segments[0].words[0].start_seconds)


async def test_no_speech_is_a_transcription_failure() -> None:
    with pytest.raises(TranscriptionFailedError):
        await adapter(FakeModel([Seg(" ", 0.0, 1.0)])).transcribe(AUDIO)


async def test_audio_that_cannot_be_decoded_is_a_transcription_failure() -> None:
    def broken(data: bytes):  # type: ignore[no-untyped-def]
        raise ValueError("Invalid data found when processing input")

    transcriber = WhisperTranscriber(
        "tiny", model_loader=lambda size: FakeModel([]), audio_decoder=broken
    )

    with pytest.raises(TranscriptionFailedError) as caught:
        await transcriber.transcribe(AUDIO)
    # The decoder's own text (FFmpeg/PyAV internals) stays in the log, not the job.
    assert "Invalid data found" not in str(caught.value)


async def test_a_broken_decoder_setup_is_not_blamed_on_the_audio() -> None:
    # Found with the real model: a PyAV/faster-whisper version mismatch raised
    # TypeError while decoding. Reported as TranscriptionFailedError it would have
    # failed every job PERMANENTLY although the audio was fine.
    def mismatched(data: bytes):  # type: ignore[no-untyped-def]
        raise TypeError("open() got an unexpected keyword argument 'metadata_errors'")

    transcriber = WhisperTranscriber(
        "tiny", model_loader=lambda size: FakeModel([]), audio_decoder=mismatched
    )

    with pytest.raises(TypeError):
        await transcriber.transcribe(AUDIO)


async def test_a_model_error_is_not_hidden() -> None:
    # Out of memory, a crashed runtime: not the audio's fault, so not a
    # TranscriptionFailedError (the handler will treat it as transient).
    class Exploding(FakeModel):
        def transcribe(self, audio, **kwargs):  # type: ignore[no-untyped-def]
            raise RuntimeError("CUDA out of memory")

    with pytest.raises(RuntimeError):
        await adapter(Exploding([])).transcribe(AUDIO)


async def test_the_model_is_loaded_once_and_only_when_first_needed() -> None:
    model = FakeModel([Seg("Hi.", 0.0, 1.0)])
    transcriber = adapter(model)
    assert transcriber.loads == []  # type: ignore[attr-defined]

    await transcriber.transcribe(AUDIO)
    await transcriber.transcribe(AUDIO)

    assert transcriber.loads == ["tiny"]  # type: ignore[attr-defined]


# --- review of wave 3, round 3: language codes and video without audio ----------


@pytest.mark.parametrize(
    ("given", "sent"), [("en-US", "en"), ("EN", "en"), ("pt_BR", "pt"), (" vi ", "vi")]
)
async def test_common_language_forms_are_normalized(given: str, sent: str) -> None:
    model = FakeModel([Seg("Hi.", 0.0, 1.0)])

    await adapter(model, supported_languages={"en", "pt", "vi"}).transcribe(
        AUDIO, TranscriptionOptions(language=given)
    )

    assert model.calls[0]["language"] == sent


@pytest.mark.parametrize("language", ["klingon", "xx-YY"])
async def test_an_unsupported_language_is_a_transcription_failure(language: str) -> None:
    # Retrying with the same lesson language fails the same way: the user has to
    # change it and resubmit, so it must not be recorded as TRANSIENT.
    model = FakeModel([Seg("Hi.", 0.0, 1.0)])

    with pytest.raises(TranscriptionFailedError, match="language"):
        await adapter(model, supported_languages={"en"}).transcribe(
            AUDIO, TranscriptionOptions(language=language)
        )
    assert model.calls == []


def video_without_audio() -> bytes:
    av = pytest.importorskip("av")
    np = pytest.importorskip("numpy")
    import io

    buffer = io.BytesIO()
    container = av.open(buffer, "w", format="mp4")
    stream = container.add_stream("mpeg4", rate=10)
    stream.width = stream.height = 32
    stream.pix_fmt = "yuv420p"
    frame = av.VideoFrame.from_ndarray(np.zeros((32, 32, 3), np.uint8), format="rgb24")
    for _ in range(3):
        for packet in stream.encode(frame):
            container.mux(packet)
    for packet in stream.encode():
        container.mux(packet)
    container.close()
    return buffer.getvalue()


async def test_a_video_without_an_audio_track_is_a_transcription_failure() -> None:
    # Real decoder (needs PyAV, from requirements-worker.txt): faster-whisper itself
    # raises IndexError here, which would have been recorded as TRANSIENT.
    pytest.importorskip("faster_whisper")
    media = MediaFile(video_without_audio(), "video/mp4", "silent.mp4")
    transcriber = WhisperTranscriber("tiny", model_loader=lambda size: FakeModel([]))

    with pytest.raises(TranscriptionFailedError, match="audio"):
        await transcriber.transcribe(media)


def wav_with_unknown_codec(format_tag: int) -> bytes:
    """A RIFF/WAVE file whose codec PyAV cannot open: it still lists an audio stream,
    but with no codec context. Fed to faster-whisper's decoder it crashed the whole
    process with SIGBUS (PyAV 15.1, faster-whisper 1.2.1)."""
    import struct

    samples = b"\x00\x01" * 8000
    fmt = struct.pack("<HHIIHH", format_tag, 1, 16000, 32000, 2, 16)
    body = (
        b"WAVE"
        + b"fmt "
        + struct.pack("<I", len(fmt))
        + fmt
        + b"data"
        + struct.pack("<I", len(samples))
        + samples
    )
    return b"RIFF" + struct.pack("<I", len(body)) + body


@pytest.mark.parametrize("format_tag", [0x1234, 0xFFFE])
async def test_audio_with_a_codec_that_cannot_be_opened_is_a_transcription_failure(
    format_tag: int,
) -> None:
    pytest.importorskip("faster_whisper")
    media = MediaFile(wav_with_unknown_codec(format_tag), "audio/wav", "odd.wav")
    transcriber = WhisperTranscriber("tiny", model_loader=lambda size: FakeModel([]))

    with pytest.raises(TranscriptionFailedError, match="audio"):
        await transcriber.transcribe(media)


class Streams:
    def __init__(self, audio: list) -> None:  # type: ignore[type-arg]
        self.audio = audio


class Container:
    def __init__(self, *codec_contexts: object) -> None:
        self.streams = Streams([type("S", (), {"codec_context": c})() for c in codec_contexts])


@pytest.mark.parametrize(
    ("container", "message"),
    [
        (Container(), "no audio track"),
        (Container(None), "cannot be decoded"),
        # faster-whisper decodes only the FIRST audio stream (decode(audio=0)): a good
        # second stream does not make a broken first one safe.
        (Container(None, object()), "cannot be decoded"),
    ],
)
def test_the_first_audio_stream_must_be_decodable(container: Container, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        check_first_audio_stream(container)


def test_a_decodable_first_stream_passes() -> None:
    check_first_audio_stream(Container(object(), None))


# --- language list (PR #39 review): public API, read off the event loop -----------


class ModelWithLanguages(FakeModel):
    """Like faster_whisper.WhisperModel: lists its own languages (public property)."""

    def __init__(self, languages: list[str]) -> None:
        super().__init__([Seg("Hi.", 0.0, 1.0)])
        self._languages = languages
        self.read_in: list[threading.Thread] = []

    @property
    def supported_languages(self) -> list[str]:
        self.read_in.append(threading.current_thread())
        return self._languages


async def test_the_language_list_comes_from_the_model_off_the_event_loop() -> None:
    # As build_base_transcriber does: no supported_languages given.
    model = ModelWithLanguages(["en"])
    transcriber = WhisperTranscriber(
        "base", model_loader=lambda size: model, audio_decoder=lambda data: DECODED
    )

    await transcriber.transcribe(AUDIO, TranscriptionOptions(language="en-US"))
    with pytest.raises(TranscriptionFailedError, match="does not support"):
        await transcriber.transcribe(AUDIO, TranscriptionOptions(language="vi"))

    assert [call["language"] for call in model.calls] == ["en"]
    assert model.read_in
    assert threading.main_thread() not in model.read_in


# --- fingerprint for A's cache key (PR #25) ---------------------------------------


def test_the_fingerprint_names_everything_that_changes_the_transcript() -> None:
    # A's CachedTranscriber puts this in the key: model, compute type, VAD and C's
    # own post-processing version all change the output, so all of them are in it.
    assert WhisperTranscriber("base").fingerprint == "whisper:base:cpu:int8:vad:v2"
    assert (
        WhisperTranscriber("small", compute_type="float16", vad_filter=False).fingerprint
        == "whisper:small:cpu:float16:novad:v2"
    )


def test_the_fingerprint_tells_devices_apart() -> None:
    # PR #39 review: cpu and cuda can word the same audio differently.
    cpu, cuda = WhisperTranscriber("base"), WhisperTranscriber("base", device="cuda")
    assert cpu.fingerprint != cuda.fingerprint


def test_the_fingerprint_needs_no_model() -> None:
    loads: list[str] = []
    WhisperTranscriber("base", model_loader=lambda size: loads.append(size)).fingerprint  # noqa: B018
    assert loads == []


# --- English-only models (review: base.en silently switched vi to en) -------------


async def test_an_english_only_model_refuses_another_language_before_loading() -> None:
    # faster-whisper turns any language into "en" for a *.en model with only a log
    # warning: a Vietnamese lesson would get an English transcript, cached under "vi".
    loads: list[str] = []
    transcriber = WhisperTranscriber(
        "base.en", model_loader=lambda size: loads.append(size), audio_decoder=lambda d: DECODED
    )

    with pytest.raises(TranscriptionFailedError, match="language"):
        await transcriber.transcribe(AUDIO, TranscriptionOptions(language="vi"))
    assert loads == []


async def test_an_english_only_model_still_takes_english() -> None:
    model = FakeModel([Seg("Hello.", 0.0, 1.0)])
    transcriber = WhisperTranscriber(
        "small.en", model_loader=lambda size: model, audio_decoder=lambda d: DECODED
    )

    await transcriber.transcribe(AUDIO, TranscriptionOptions(language="en-US"))

    assert model.calls[0]["language"] == "en"


# --- choosing the provider from settings -------------------------------------------


def test_the_fake_provider_needs_no_model() -> None:
    assert isinstance(
        build_base_transcriber(Settings(transcriber_provider="fake")), FakeTranscriber
    )


def test_the_whisper_provider_builds_the_adapter_without_loading_it() -> None:
    transcriber = build_base_transcriber(
        Settings(transcriber_provider="whisper", transcriber_model="tiny")
    )
    assert isinstance(transcriber, WhisperTranscriber)


def test_an_unknown_provider_is_refused_at_startup() -> None:
    with pytest.raises(ValueError, match="openai"):
        build_base_transcriber(Settings(transcriber_provider="openai"))


# --- the real model (slow, downloads weights): opt in with RUN_WHISPER_TESTS=1 ----

SPOKEN_SENTENCE = "Hello. This is a short dictation test."
# A fixed recording of SPOKEN_SENTENCE makes the result the same on every machine.
# Without one, macOS `say` speaks it (not reproducible: one reviewer got 0 frames).
FIXED_SAMPLE = os.getenv("WHISPER_TEST_AUDIO")

whisper_available = FIXED_SAMPLE is not None or shutil.which("say") is not None
try:
    import faster_whisper  # noqa: F401
except ImportError:
    whisper_available = False


def spoken_sample(tmp_path: Path) -> MediaFile:
    if FIXED_SAMPLE:
        path = Path(FIXED_SAMPLE)
        return MediaFile(path.read_bytes(), "audio/wav", path.name)
    path = tmp_path / "hello.aiff"
    subprocess.run(["say", "-o", str(path), SPOKEN_SENTENCE], check=True)
    import av

    with av.open(str(path)) as container:
        frames = sum(frame.samples for frame in container.decode(audio=0))
    if frames == 0:
        pytest.skip("`say` produced an empty file; set WHISPER_TEST_AUDIO to a recording")
    return MediaFile(path.read_bytes(), "audio/aiff", path.name)


@pytest.mark.whisper
@pytest.mark.skipif(
    os.getenv("RUN_WHISPER_TESTS") != "1" or not whisper_available,
    reason="real Whisper: set RUN_WHISPER_TESTS=1, install requirements-worker.txt, "
    "and give WHISPER_TEST_AUDIO (a recording of SPOKEN_SENTENCE) or use macOS `say`",
)
async def test_real_whisper_transcribes_a_short_spoken_sentence(tmp_path: Path) -> None:
    media = spoken_sample(tmp_path)

    result = await WhisperTranscriber(os.getenv("WHISPER_TEST_MODEL", "tiny")).transcribe(
        media, TranscriptionOptions(language="en")
    )

    assert "dictation" in result.text.lower()
    assert result.segments
    assert all(0 <= s.start_seconds < s.end_seconds for s in result.segments)
