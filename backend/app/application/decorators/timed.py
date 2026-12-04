"""Timing/logging decorator for use cases.

Note the difference from `CachedTranscriber`: a use case has no shared
interface to implement, so this is a duck-typed variant of the Decorator
pattern rather than the textbook form. It forwards `execute` and leaves
everything else to `__getattr__`, so wrapping stays transparent.

It needs no logging setup of its own: `RequestContextMiddleware` already puts
the request id in a contextvar, so every line printed here is attributable to
one request.
"""

import logging
import time
from typing import Any, cast

from app.domain.exceptions import DomainError

logger = logging.getLogger("app.timing")


class TimedUseCase:
    def __init__(self, inner: Any, name: str | None = None) -> None:
        self._inner = inner
        self._name = name or type(inner).__name__

    async def execute(self, *args: Any, **kwargs: Any) -> Any:
        started = time.perf_counter()
        try:
            result = await self._inner.execute(*args, **kwargs)
        except Exception as error:
            # A DomainError is the use case saying no (wrong password, not
            # found): expected, so INFO. Anything else is a fault: WARNING.
            # Wrapping every use case would otherwise bury the real faults
            # under one warning per mistyped password.
            level = logging.INFO if isinstance(error, DomainError) else logging.WARNING
            # Log the exception class, not its message: the message can carry
            # an email address or a token.
            logger.log(
                level,
                "%s failed in %.1fms (%s)",
                self._name,
                self._elapsed_ms(started),
                type(error).__name__,
            )
            raise

        logger.info("%s took %.1fms", self._name, self._elapsed_ms(started))
        return result

    @staticmethod
    def _elapsed_ms(started: float) -> float:
        return (time.perf_counter() - started) * 1000

    def __getattr__(self, item: str) -> Any:
        """Forward anything else, so the wrapper is a drop-in replacement."""
        return getattr(self._inner, item)


def timed[UseCaseT](use_case: UseCaseT, name: str | None = None) -> UseCaseT:
    """Wrap a use case in `TimedUseCase` and keep its type for the caller.

    The dependency providers return `timed(RegisterUser(...))`, so an endpoint
    still declares the use case it asked for and never learns it was wrapped.
    The cast is honest only because the wrapper forwards everything it does not
    define itself.
    """
    return cast(UseCaseT, TimedUseCase(use_case, name))
