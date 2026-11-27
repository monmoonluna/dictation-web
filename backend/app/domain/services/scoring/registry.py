"""Registry and auto-discovery for ScoringStrategy implementations."""

from collections.abc import Callable

from app.domain.exceptions.practice_errors import UnknownScoringStrategyError
from app.domain.ports.scoring_strategy import ScoringStrategy


class ScoringStrategyRegistry:
    """Central registry for scoring strategies (Strategy + Factory)."""

    _strategies: dict[str, type[ScoringStrategy]] = {}
    _discovered: bool = False

    @classmethod
    def register(cls, name: str, impl: type[ScoringStrategy]) -> None:
        """Register a strategy class under the given name."""
        cls._strategies[name] = impl

    @classmethod
    def _ensure_discovered(cls) -> None:
        if not cls._discovered:
            from app.domain.services.scoring import discover_strategies

            cls._discovered = True
            discover_strategies()

    @classmethod
    def create(cls, name: str) -> ScoringStrategy:
        """Instantiate a registered strategy by name."""
        cls._ensure_discovered()
        impl = cls._strategies.get(name)
        if impl is None:
            raise UnknownScoringStrategyError(f"Unknown scoring strategy: {name}")
        return impl()

    @classmethod
    def available(cls) -> list[str]:
        """Return sorted names of all registered strategies."""
        cls._ensure_discovered()
        return sorted(cls._strategies.keys())


def scoring_strategy(name: str) -> Callable[[type[ScoringStrategy]], type[ScoringStrategy]]:
    """Class decorator to register a ScoringStrategy under `name`."""

    def decorator(cls: type[ScoringStrategy]) -> type[ScoringStrategy]:
        ScoringStrategyRegistry.register(name, cls)
        return cls

    return decorator
