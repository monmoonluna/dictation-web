"""Progress reported while a transcription runs (issue #60).

What is pinned here is the port's contract, once per implementation: reports
come in order, a broken listener never costs the transcription, a cache hit
reports nothing, and nothing arrives after the call is over.
"""

import asyncio
import logging
import threading
from dataclasses import dataclass

import pytest

from app.domain.ports.media_source import MediaFile
from app.domain.ports.transcriber import TranscriptionOptions, TranscriptionProgress
from app.infrastructure.ai.cached_transcriber import CachedTranscriber
from app.infrastructure.ai.fake_transcriber import FakeTranscriber
from app.infrastructure.ai.whisper_transcriber import WhisperTranscriber
from app.infrastructure.cache.in_memory_cache import InMemoryCache

AUDIO = MediaFile(buffer=b"RIFF-fake", mime_type="audio/wav", filename="a.wav")


@dataclass
class Seg:
    text: str
    start: float
    end: float
    words: list | None = None


@dataclass
class Info:
    language: str
    duration: float


class FakeModel:
    """Like faster-whisper: a lazy generator, the work happens while iterating."""

    def __init__(self, segments: list[Seg], duration: float = 10.0, on_segment=None) -> None:
        self.segments = segments
        self.info = Info("en", duration)
        self.on_segment = on_segment

    def transcribe(self, audio, **kwargs):  # type: ignore[no-untyped-def]
        def generate():  # type: ignore[no-untyped-def]
            for index, segment in enumerate(self.segments):
                if self.on_segment is not None:
                    self.on_segment(index)
                yield segment

        return generate(), self.info


def whisper(model: FakeModel, **kwargs) -> WhisperTranscriber:  # type: ignore[no-untyped-def]
    return WhisperTranscriber(
        "tiny",
        model_loader=lambda size: model,
        audio_decoder=lambda data: [0.0],
        supported_languages={"en"},
        **kwargs,
    )


class Listener:
    def __init__(self) -> None:
        self.reports: list[TranscriptionProgress] = []
        self.threads: set[int] = set()

    async def __call__(self, progress: TranscriptionProgress) -> None:
        self.threads.add(threading.get_ident())
        self.reports.append(progress)


# --- the value object ------------------------------------------------------------


@pytest.mark.parametrize(
    ("done", "total", "expected"),
    [
        (0.0, 10.0, 0.0),
        (2.5, 10.0, 0.25),
        (10.0, 10.0, 1.0),
        (10.4, 10.0, 1.0),  # a last segment that ends past the reported duration
        (-1.0, 10.0, 0.0),
        (3.0, 0.0, 0.0),  # a provider that reports no duration: no ZeroDivisionError
        (3.0, float("nan"), 0.0),
        (float("inf"), 10.0, 0.0),
    ],
)
def test_fraction_is_always_between_zero_and_one(done, total, expected) -> None:  # type: ignore[no-untyped-def]
    assert TranscriptionProgress(done, total, 1).fraction == expected


# --- the Whisper adapter ---------------------------------------------------------


async def test_whisper_reports_once_per_segment_in_order() -> None:
    model = FakeModel([Seg(" One.", 0.0, 2.0), Seg(" Two.", 2.0, 5.0), Seg(" Three.", 5.0, 10.0)])
    listener = Listener()

    result = await whisper(model).transcribe(AUDIO, on_progress=listener)

    assert listener.reports == [
        TranscriptionProgress(2.0, 10.0, 1),
        TranscriptionProgress(5.0, 10.0, 2),
        TranscriptionProgress(10.0, 10.0, 3),
    ]
    assert [r.fraction for r in listener.reports] == [0.2, 0.5, 1.0]
    assert len(result.segments) == 3


async def test_whisper_delivers_reports_on_the_event_loop_not_the_worker_thread() -> None:
    """The listener writes to Redis with an asyncio client; calling it from the
    transcription thread would use that client from the wrong thread."""
    listener = Listener()

    await whisper(FakeModel([Seg(" One.", 0.0, 2.0)])).transcribe(AUDIO, on_progress=listener)

    assert listener.threads == {threading.get_ident()}


async def test_a_blank_segment_still_moves_progress_forward() -> None:
    """It is dropped from the transcript, but the audio up to its end is done."""
    model = FakeModel([Seg(" One.", 0.0, 2.0), Seg("  ", 2.0, 8.0)])
    listener = Listener()

    result = await whisper(model).transcribe(AUDIO, on_progress=listener)

    assert [r.processed_seconds for r in listener.reports] == [2.0, 8.0]
    assert len(result.segments) == 1


async def test_whisper_without_a_listener_behaves_as_before() -> None:
    result = await whisper(FakeModel([Seg(" One.", 0.0, 2.0)])).transcribe(
        AUDIO, TranscriptionOptions(language="en")
    )

    assert result.text == "One."


async def test_a_listener_that_raises_is_dropped_and_the_transcript_survives(caplog) -> None:  # type: ignore[no-untyped-def]
    calls = 0

    async def broken(progress: TranscriptionProgress) -> None:
        nonlocal calls
        calls += 1
        raise ConnectionError("redis is down")

    model = FakeModel([Seg(" One.", 0.0, 2.0), Seg(" Two.", 2.0, 5.0), Seg(" Three.", 5.0, 9.0)])
    with caplog.at_level(logging.WARNING):
        result = await whisper(model).transcribe(AUDIO, on_progress=broken)

    assert result.text == "One. Two. Three."
    assert calls == 1  # dropped after the first failure, not retried per segment
    warnings = [r for r in caplog.records if "progress listener failed" in r.message]
    assert len(warnings) == 1
    assert "ConnectionError" in warnings[0].message


async def test_a_listener_that_hangs_costs_one_timeout_not_the_transcription() -> None:
    started = 0

    async def stuck(progress: TranscriptionProgress) -> None:
        nonlocal started
        started += 1
        await asyncio.sleep(60)

    model = FakeModel([Seg(" One.", 0.0, 2.0), Seg(" Two.", 2.0, 5.0)])
    transcriber = whisper(model, progress_timeout_seconds=0.05)

    result = await asyncio.wait_for(transcriber.transcribe(AUDIO, on_progress=stuck), timeout=5)

    assert result.text == "One. Two."
    assert started == 1


async def test_a_listener_that_is_not_async_does_not_fail_the_transcription() -> None:
    seen: list[TranscriptionProgress] = []

    result = await whisper(FakeModel([Seg(" One.", 0.0, 2.0)])).transcribe(
        AUDIO,
        on_progress=seen.append,  # type: ignore[arg-type]
    )

    assert result.text == "One."


async def test_nothing_is_reported_after_transcribe_was_cancelled() -> None:
    """`to_thread` cannot stop its thread: after a cancel it keeps decoding. It must
    not keep reporting progress for a job the caller has already given up on."""
    first_segment_reached = threading.Event()
    release = threading.Event()
    finished = threading.Event()

    def on_segment(index: int) -> None:
        if index == 1:
            first_segment_reached.set()
            release.wait(timeout=5)
        if index == 2:
            finished.set()

    model = FakeModel(
        [Seg(" One.", 0.0, 2.0), Seg(" Two.", 2.0, 5.0), Seg(" Three.", 5.0, 9.0)],
        on_segment=on_segment,
    )
    listener = Listener()
    task = asyncio.create_task(whisper(model).transcribe(AUDIO, on_progress=listener))

    await asyncio.to_thread(first_segment_reached.wait, 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    release.set()
    await asyncio.to_thread(finished.wait, 5)
    await asyncio.sleep(0.05)  # room for a late report to land, if one were sent

    assert [r.segments_done for r in listener.reports] == [1]


async def test_a_failed_transcription_still_reported_what_it_got_through() -> None:
    def explode(index: int) -> None:
        if index == 1:
            raise RuntimeError("out of memory")

    model = FakeModel([Seg(" One.", 0.0, 2.0), Seg(" Two.", 2.0, 5.0)], on_segment=explode)
    listener = Listener()

    with pytest.raises(RuntimeError, match="out of memory"):
        await whisper(model).transcribe(AUDIO, on_progress=listener)

    assert [r.segments_done for r in listener.reports] == [1]


# --- the cache decorator ---------------------------------------------------------


async def test_the_cache_passes_the_listener_through_on_a_miss() -> None:
    model = FakeModel([Seg(" One.", 0.0, 2.0), Seg(" Two.", 2.0, 10.0)])
    listener = Listener()

    await CachedTranscriber(whisper(model), InMemoryCache()).transcribe(AUDIO, on_progress=listener)

    assert [r.fraction for r in listener.reports] == [0.2, 1.0]


async def test_a_cache_hit_reports_nothing() -> None:
    decorated = CachedTranscriber(whisper(FakeModel([Seg(" One.", 0.0, 2.0)])), InMemoryCache())
    await decorated.transcribe(AUDIO)
    listener = Listener()

    hit = await decorated.transcribe(AUDIO, on_progress=listener)

    assert hit.text == "One."
    assert listener.reports == []


async def test_the_listener_is_not_part_of_the_cache_key() -> None:
    """Who is listening does not change the transcript: with or without a listener
    it is the same entry, or every watched job would be a miss."""
    inner = FakeTranscriber()
    decorated = CachedTranscriber(inner, InMemoryCache())

    await decorated.transcribe(AUDIO, on_progress=Listener())
    await decorated.transcribe(AUDIO)
    await decorated.transcribe(AUDIO, on_progress=Listener())

    assert inner.call_count == 1


# --- the fake --------------------------------------------------------------------


async def test_the_fake_reports_once_per_sentence_and_ends_at_one() -> None:
    listener = Listener()

    result = await FakeTranscriber().transcribe(AUDIO, on_progress=listener)

    assert [r.segments_done for r in listener.reports] == list(range(1, len(result.segments) + 1))
    assert listener.reports[-1].fraction == 1.0


async def test_the_fake_survives_a_listener_that_raises() -> None:
    async def broken(progress: TranscriptionProgress) -> None:
        raise ConnectionError("redis is down")

    result = await FakeTranscriber().transcribe(AUDIO, on_progress=broken)

    assert result.segments


async def test_the_fake_survives_a_listener_that_hangs() -> None:
    started = 0

    async def stuck(progress: TranscriptionProgress) -> None:
        nonlocal started
        started += 1
        await asyncio.sleep(60)

    transcriber = FakeTranscriber(progress_timeout_seconds=0.05)

    result = await asyncio.wait_for(transcriber.transcribe(AUDIO, on_progress=stuck), timeout=5)

    assert result.segments
    assert started == 1


@pytest.mark.parametrize("listening", [True, False])
async def test_a_cancelled_transcription_stops_decoding(listening: bool) -> None:
    reached, release = threading.Event(), threading.Event()
    asked: list[int] = []
    closed = threading.Event()

    def on_segment(index: int) -> None:
        asked.append(index)
        if index == 1:
            reached.set()
            release.wait(timeout=5)

    class ClosingModel(FakeModel):
        def transcribe(self, audio, **kwargs):  # type: ignore[no-untyped-def]
            segments, info = super().transcribe(audio, **kwargs)

            def watched():  # type: ignore[no-untyped-def]
                yield from segments
                closed.set()  # only reached if every segment was decoded

            return watched(), info

    model = ClosingModel(
        [Seg(f" {n}.", float(n), n + 1.0) for n in range(5)], on_segment=on_segment
    )
    task = asyncio.create_task(
        whisper(model).transcribe(AUDIO, on_progress=Listener() if listening else None)
    )
    await asyncio.to_thread(reached.wait, 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    release.set()
    await asyncio.sleep(0.2)

    assert asked == [0, 1]
    assert not closed.is_set()
