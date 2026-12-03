"""WhisperTranscriber: the faster-whisper adapter behind `TranscriberPort`.

Adapter (Ports & Adapters). The worker, the handler and A's cache decorator only
know `TranscriberPort`; this class is the one place that knows faster-whisper.
Swap it for `FakeTranscriber` in tests, or for another engine later, without
touching anything above it.

Three things worth knowing for the exam:
- Lazy model: weights are loaded on the first call, not at import, so the API
  (which builds a transcriber but never runs one) and the unit tests never pay
  for it. `faster_whisper` itself is imported lazily for the same reason: only
  the worker image installs it (requirements-worker.txt).
- Off the event loop: decoding and inference are CPU work that blocks for
  seconds; `asyncio.to_thread` keeps the worker's loop (and its stop signal)
  responsive.
- Error meaning: audio that cannot be decoded or holds no speech is the
  media's fault, so it becomes `TranscriptionFailedError` (the handler records
  PERMANENT). A model failure (out of memory, crash) is left as is and treated
  as TRANSIENT.
"""

import asyncio
import io
import logging
import math
from collections.abc import Callable, Collection
from typing import Any

from app.domain.exceptions import TranscriptionFailedError
from app.domain.ports.media_source import MediaFile
from app.domain.ports.transcriber import (
    TranscriberPort,
    TranscriptionOptions,
    TranscriptionResult,
    TranscriptSegment,
    TranscriptWord,
)

# Bump when `_run` changes what it returns (trimming, dropping blanks, word times),
# so cached transcripts made the old way are not served as the new way.
# v2: word times are returned, and negative times become 0.
POSTPROCESS_VERSION = "v2"

logger = logging.getLogger(__name__)

type ModelLoader = Callable[[str], Any]
type AudioDecoder = Callable[[bytes], Any]


def _load_faster_whisper(model_size: str, device: str, compute_type: str) -> Any:
    from faster_whisper import WhisperModel  # lazy: only the worker image has it

    return WhisperModel(model_size, device=device, compute_type=compute_type)


def _decode_with_faster_whisper(data: bytes) -> Any:
    import av  # PyAV, installed with faster-whisper
    from faster_whisper import decode_audio  # 16 kHz mono float32, via PyAV

    with av.open(io.BytesIO(data)) as container:
        check_first_audio_stream(container)
    return decode_audio(io.BytesIO(data))


def check_first_audio_stream(container: Any) -> None:
    """Refuse media that faster-whisper's decoder cannot handle, before it runs.

    - No audio track (a video with picture only): decode_audio raises IndexError,
      which says nothing about the media. Checked here instead of catching every
      IndexError, which would hide real library bugs.
    - An audio stream PyAV lists but cannot open (unknown WAV format tag: no codec
      context): decode_audio crashed the whole worker process (SIGBUS, PyAV 15.1),
      losing the command. Only the first stream matters: it is the one decoded.
    """
    streams = container.streams.audio
    if not streams:
        raise ValueError("The media has no audio track")
    # faster-whisper decodes only the first audio stream (`container.decode(audio=0)`),
    # so that is the one to check; a good second stream does not make it safe.
    if streams[0].codec_context is None:
        raise ValueError("The media's audio track uses a codec that cannot be decoded")


def is_english_only(model_size: str) -> bool:
    """Whisper's English-only checkpoints are named `tiny.en`, `base.en`, `small.en`..."""
    return model_size.strip().lower().endswith(".en")


def normalize_language(language: str) -> str:
    """'en-US', 'EN', 'pt_BR', ' vi ' -> 'en', 'en', 'pt', 'vi' (Whisper's codes)."""
    return language.strip().lower().replace("_", "-").split("-")[0]


def _seconds(value: Any) -> float:
    """A slightly negative time means "at the start". NaN and infinity are passed on
    unchanged: they are broken values, and later checks must be able to see that."""
    seconds = float(value)
    return 0.0 if math.isfinite(seconds) and seconds < 0 else seconds


def _words(segment: Any) -> tuple[TranscriptWord, ...]:
    """`word` is not trimmed: its leading space marks where words are separated."""
    return tuple(
        TranscriptWord(w.word, _seconds(w.start), _seconds(w.end)) for w in segment.words or ()
    )


class WhisperTranscriber(TranscriberPort):
    def __init__(
        self,
        model_size: str = "base",
        *,
        device: str = "cpu",
        compute_type: str = "int8",
        vad_filter: bool = True,
        model_loader: ModelLoader | None = None,
        audio_decoder: AudioDecoder | None = None,
        supported_languages: Collection[str] | None = None,
    ) -> None:
        if supported_languages is None and is_english_only(model_size):
            # faster-whisper silently turns any other language into "en" for these
            # models: a Vietnamese lesson would get an English transcript, cached under
            # "vi". Refusing other codes up front turns that into a clear failure.
            supported_languages = {"en"}
        self._supported_languages = (
            frozenset(supported_languages) if supported_languages is not None else None
        )
        self._model_size = model_size
        self._device = device
        self._compute_type = compute_type
        self._vad_filter = vad_filter  # skip silence/music-only stretches (design: VAD)
        self._load = model_loader or (lambda size: _load_faster_whisper(size, device, compute_type))
        self._decode = audio_decoder or _decode_with_faster_whisper
        self._model: Any = None
        self._model_lock = asyncio.Lock()

    @property
    def fingerprint(self) -> str:
        """Names what produced a transcript, for A's cache key (PR #25).

        Everything that changes the output is in it: the model, the device and
        the compute type (cpu/cuda, int8/float16 can word things differently), whether
        VAD skips silence, and POSTPROCESS_VERSION for C's own segment clean-up. Built from the
        constructor values, so reading it never loads the model.
        """
        vad = "vad" if self._vad_filter else "novad"
        return (
            f"whisper:{self._model_size}:{self._device}:{self._compute_type}"
            f":{vad}:{POSTPROCESS_VERSION}"
        )

    async def transcribe(
        self,
        media: MediaFile,
        options: TranscriptionOptions | None = None,
    ) -> TranscriptionResult:
        language = options.language if options else None
        if self._supported_languages is not None:
            # Known without the model (`.en`): refuse before paying for the load.
            language = self._language(language, self._supported_languages)
        model = await self._loaded_model()
        return await asyncio.to_thread(self._run, model, media.buffer, language)

    @staticmethod
    def _language(language: str | None, supported: Collection[str]) -> str | None:
        """None lets Whisper detect it. An unknown code is the lesson's data, not an
        outage: retrying fails the same way, so it is a TranscriptionFailedError
        (PERMANENT); the user fixes the lesson language and resubmits."""
        if language is None:
            return None
        code = normalize_language(language)
        if code not in supported:
            raise TranscriptionFailedError(f"Whisper does not support the language {language!r}")
        return code

    async def _loaded_model(self) -> Any:
        async with self._model_lock:  # two first calls must not load twice
            if self._model is None:
                self._model = await asyncio.to_thread(self._load, self._model_size)
        return self._model

    def _run(self, model: Any, data: bytes, language: str | None) -> TranscriptionResult:
        if self._supported_languages is None and language is not None:
            # faster-whisper's public list; read here because `_run` is in a thread.
            language = self._language(language, model.supported_languages)
        try:
            audio = self._decode(data)
        except ValueError as error:
            # PyAV's InvalidDataError (corrupt or non-audio input) is a ValueError.
            # Anything else (TypeError from a library mismatch, MemoryError) is not
            # the audio's fault and must not become a PERMANENT failure.
            logger.warning("audio could not be decoded: %r", error)
            # Fixed text: the decoder's own message (FFmpeg/PyAV internals) is for the log.
            raise TranscriptionFailedError("The audio cannot be decoded") from error

        raw_segments, info = model.transcribe(
            audio, language=language, vad_filter=self._vad_filter, word_timestamps=True
        )
        # faster-whisper returns a lazy generator: the real work happens here.
        segments = [
            TranscriptSegment(text, _seconds(s.start), _seconds(s.end), _words(s))
            for s in raw_segments
            if (text := s.text.strip())
        ]
        if not segments:
            raise TranscriptionFailedError("No speech was found in the audio")

        return TranscriptionResult(
            text=" ".join(s.text for s in segments),
            language=info.language,
            duration_seconds=float(info.duration),
            segments=segments,
        )
