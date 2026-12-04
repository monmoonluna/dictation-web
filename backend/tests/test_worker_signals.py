"""The worker's stop signals must also work where add_signal_handler does not exist.

Windows' ProactorEventLoop raises NotImplementedError for add_signal_handler, and
the README runs `python -m app.worker` locally, so the worker must fall back.
"""

import asyncio
import signal
import sys

import pytest

from app.worker.__main__ import install_stop_handlers


class NoSignalSupport:
    """Stands in for a Windows event loop."""

    def add_signal_handler(self, *_: object) -> None:
        raise NotImplementedError

    def call_soon_threadsafe(self, callback, *args):  # type: ignore[no-untyped-def]
        callback(*args)


def test_falls_back_to_signal_signal_when_the_loop_has_no_signal_support(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    installed: dict[int, object] = {}
    monkeypatch.setattr(
        signal, "signal", lambda signum, handler: installed.__setitem__(signum, handler)
    )
    stop = asyncio.Event()

    install_stop_handlers(NoSignalSupport(), stop)  # must not raise

    assert signal.SIGINT in installed
    installed[signal.SIGINT](signal.SIGINT, None)  # type: ignore[operator]
    assert stop.is_set()


@pytest.mark.skipif(sys.platform == "win32", reason="no add_signal_handler on Windows")
async def test_uses_the_event_loop_handler_where_it_exists() -> None:
    loop = asyncio.get_running_loop()
    stop = asyncio.Event()
    install_stop_handlers(loop, stop)
    try:
        signal.raise_signal(signal.SIGTERM)
        # The loop gets the signal through its self-pipe, a few turns later.
        await asyncio.wait_for(stop.wait(), timeout=1)
    finally:
        for signum in (signal.SIGINT, signal.SIGTERM):
            loop.remove_signal_handler(signum)
