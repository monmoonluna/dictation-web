"""CommandQueue port: how the application hands work to the worker.

It lives in the application layer, not the domain, because the command it
carries (`ProcessMediaCommand`) is an application object and the domain must
not import the application. Redis, Celery or a fake only appear as adapters
behind this contract.
"""

from abc import ABC, abstractmethod

from app.application.commands.process_media import ProcessMediaCommand


class CommandQueue(ABC):
    @abstractmethod
    async def publish(self, command: ProcessMediaCommand) -> None:
        """Put the command on the queue.

        Raises `QueueUnavailableError` when it cannot be delivered, so callers
        never have to know which technology sits behind the port.
        """

    @abstractmethod
    async def receive(self, timeout_seconds: float) -> ProcessMediaCommand | None:
        """Take the oldest command off the queue, waiting up to `timeout_seconds`.

        Returns None when nothing arrived in time, so the caller can check
        whether it should stop and then ask again. Raises `QueueUnavailableError`
        when the queue cannot be reached.
        """
