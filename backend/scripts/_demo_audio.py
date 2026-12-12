"""Synthetic audio for the seeded demo lessons.

Why this module exists: a seeded lesson is `ready` and `local_file`, so the API
advertises an `audio_url` for it and the player fetches that URL. When no file
is there the fetch fails, the player falls back to `SpeechClockSegmentEngine`
and the browser *reads the sentence aloud* — the answer the learner is supposed
to be transcribing. The fallback is silent (`silentError: true`), so nothing on
screen says the audio is missing. Seeding rows without files is therefore not a
harmless placeholder; it is a demo that quietly gives away its own answers.

Why tones and not speech: this runs inside the API container with no TTS and no
network, and a checked-in recording would be a binary blob in the repository
that nobody can review. A tone per sentence is generated deterministically from
the sentence timings, so it demonstrates exactly what the player is supposed to
do — the pitch changes on the sentence boundary the pipeline computed, which is
`AlignTimestamps` and the segment engine working, audibly — while carrying no
intelligible words at all. Nothing can leak an answer, because there is nothing
to hear but a pitch.

What it is not: dictation material. A demo of real transcription needs a real
recording, which means uploading a file. See the note in the seed script.
"""

import io
import math
import wave
from collections.abc import Sequence

SAMPLE_RATE = 16_000
"""16 kHz mono, matching what the FFmpeg step produces for the transcriber."""

CHANNELS = 1
SAMPLE_WIDTH_BYTES = 2

_AMPLITUDE = 0.22
"""Quiet on purpose: this plays unattended on a demo machine."""

_FADE_SECONDS = 0.015
"""Long enough to kill the click at a tone edge, short enough to not blur the
sentence boundary the tone is there to mark."""

_GAP_SECONDS = 0.06
"""Silence before each sentence's tone, so two adjacent sentences are heard as
two events even when the pipeline left no gap between them."""

_PITCHES_HZ: tuple[float, ...] = (261.63, 329.63, 392.0, 440.0, 523.25)
"""A pentatonic cycle, so neighbouring sentences never share a pitch."""

_MAX_AMPLITUDE = 32767


def build_cue_wav(spans: Sequence[tuple[float, float]]) -> bytes:
    """A WAV whose pitch changes on every sentence boundary in `spans`.

    `spans` are `(start_seconds, end_seconds)` pairs in order, exactly as the
    sentences carry them. The result is a complete WAV file, PCM 16-bit mono,
    as long as the last span's end.
    """
    if not spans:
        raise ValueError("spans must not be empty")

    total_seconds = max(end for _, end in spans)
    if total_seconds <= 0:
        raise ValueError("spans must cover a positive duration")

    samples = [0.0] * (int(total_seconds * SAMPLE_RATE) + 1)

    for index, (start, end) in enumerate(spans):
        if end <= start:
            raise ValueError(f"span {index} ends before it starts: {start} -> {end}")
        _write_tone(
            samples,
            start_seconds=start + _GAP_SECONDS,
            end_seconds=end,
            pitch_hz=_PITCHES_HZ[index % len(_PITCHES_HZ)],
        )

    return _encode_wav(samples)


def _write_tone(
    samples: list[float],
    *,
    start_seconds: float,
    end_seconds: float,
    pitch_hz: float,
) -> None:
    """Add one faded sine tone into `samples`, in place."""
    first = max(0, int(start_seconds * SAMPLE_RATE))
    last = min(len(samples), int(end_seconds * SAMPLE_RATE))
    length = last - first
    if length <= 0:
        return

    fade = min(int(_FADE_SECONDS * SAMPLE_RATE), length // 2) or 1
    step = 2.0 * math.pi * pitch_hz / SAMPLE_RATE

    for offset in range(length):
        envelope = min(1.0, offset / fade, (length - offset) / fade)
        samples[first + offset] += _AMPLITUDE * envelope * math.sin(step * offset)


def _encode_wav(samples: Sequence[float]) -> bytes:
    """PCM 16-bit mono, clipped rather than wrapped."""
    frames = bytearray()
    for value in samples:
        clipped = max(-1.0, min(1.0, value))
        frames += int(clipped * _MAX_AMPLITUDE).to_bytes(2, "little", signed=True)

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as target:
        target.setnchannels(CHANNELS)
        target.setsampwidth(SAMPLE_WIDTH_BYTES)
        target.setframerate(SAMPLE_RATE)
        target.writeframes(bytes(frames))
    return buffer.getvalue()


__all__ = ["SAMPLE_RATE", "build_cue_wav"]
