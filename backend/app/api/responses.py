"""Response classes of the API."""

from collections.abc import Awaitable, Callable
from typing import Any

import anyio
from fastapi.responses import StreamingResponse
from starlette.types import Receive, Scope, Send

CLOSE_TIMEOUT_SECONDS = 2.0


class ReleasingStreamingResponse(StreamingResponse):
    """Runs `on_close` however the response ends: finished, failed, or the client gone
    before the first byte. A `finally` inside the body would miss the last case, since
    a body that was never read never runs."""

    def __init__(
        self, content: Any, *, on_close: Callable[[], Awaitable[None]], **kwargs: Any
    ) -> None:
        super().__init__(content, **kwargs)
        self._on_close = on_close

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            # Shielded: a disconnect cancels this task, and the release still has to run.
            with anyio.CancelScope(shield=True), anyio.move_on_after(CLOSE_TIMEOUT_SECONDS):
                await self._on_close()
