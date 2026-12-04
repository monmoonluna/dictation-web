"""Scoring strategies package with automatic module discovery."""

import importlib
import pkgutil

from app.domain.services.scoring._bounds import MAX_SCORING_CHARS, MAX_SCORING_TOKENS
from app.domain.services.scoring.registry import ScoringStrategyRegistry, scoring_strategy


def discover_strategies() -> None:
    """Import all strategy modules in this package so their decorators run."""
    for module_info in pkgutil.iter_modules(__path__):
        if module_info.name.startswith("_") or module_info.name == "registry":
            continue
        importlib.import_module(f"{__name__}.{module_info.name}")


__all__ = [
    "MAX_SCORING_CHARS",
    "MAX_SCORING_TOKENS",
    "ScoringStrategyRegistry",
    "discover_strategies",
    "scoring_strategy",
]
