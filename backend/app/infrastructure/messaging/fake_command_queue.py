"""A CommandQueue that needs no Redis.

Keeps published commands in a list so a test can look at them, and can pretend
the queue is down. Same idea as `FakeTranscriber`: the use cases are built and
tested against it while the real adapter is still being written.
"""

import asyncio

from app.application.commands.process_media import ProcessMediaCommand
from app.application.ports.command_queue import CommandQueue
from app.domain.exceptions import QueueUnavailableError


class FakeCommandQueue(CommandQueue):
    def __init__(self) -> None:
        self.published: list[ProcessMediaCommand] = []  # everything ever sent, for tests
        self._inbox: asyncio.Queue[ProcessMediaCommand] = asyncio.Queue()
        self._down = False

    def go_down(self) -> None:
        self._down = True

    def come_back(self) -> None:
        self._down = False

    async def publish(self, command: ProcessMediaCommand) -> None:
        if self._down:
            raise QueueUnavailableError("The queue is not reachable")
        self.published.append(command)
        self._inbox.put_nowait(command)

    async def receive(self, timeout_seconds: float) -> ProcessMediaCommand | None:
        if self._down:
            raise QueueUnavailableError("The queue is not reachable")
        if timeout_seconds <= 0:
            try:
                return self._inbox.get_nowait()
            except asyncio.QueueEmpty:
                return None
        try:
            return await asyncio.wait_for(self._inbox.get(), timeout=timeout_seconds)
        except TimeoutError:
            return None
