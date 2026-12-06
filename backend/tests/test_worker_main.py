"""`main()` runs the sweeper beside the loop, and stops it with the loop."""

import asyncio

import pytest

import app.worker.__main__ as entry
from app.infrastructure.messaging.redis_job_progress import RedisJobProgressStore


async def test_main_starts_the_sweeper_and_cancels_it_on_shutdown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []
    started = asyncio.Event()

    async def sweeper(sweep, stop) -> None:  # type: ignore[no-untyped-def]
        # Without the progress store a long transcription would be failed as stuck.
        assert isinstance(sweep._progress, RedisJobProgressStore)
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            events.append("sweeper cancelled")
            raise

    class Worker:
        async def run(self, stop: asyncio.Event) -> None:
            await started.wait()
            events.append("worker ran")

    class Closable:
        async def aclose(self) -> None:
            events.append("closed")

        dispose = aclose

    monkeypatch.setattr(entry, "run_sweeper", sweeper)
    chosen = object()
    built: dict[str, object] = {}

    def build_worker(*args: object, **kwargs: object) -> Worker:
        built.update(kwargs)
        return Worker()

    monkeypatch.setattr(entry, "choose_preparer", lambda settings: chosen)
    monkeypatch.setattr(entry, "build_worker", build_worker)
    monkeypatch.setattr(entry, "get_queue_client", Closable)
    monkeypatch.setattr(entry, "get_engine", Closable)
    monkeypatch.setattr(entry, "install_stop_handlers", lambda *args: None)
    await asyncio.wait_for(entry.main(), 2)
    assert events == ["worker ran", "sweeper cancelled", "closed", "closed"]
    assert built["preparer"] is chosen  # main() hands the chosen preparer to build_worker
