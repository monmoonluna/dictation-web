"""Cross-cutting decorators for use cases."""

from app.application.decorators.timed import TimedUseCase, timed

__all__ = ["TimedUseCase", "timed"]
