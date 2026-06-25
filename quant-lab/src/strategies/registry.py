"""Strategy registry — name → class, for swap-by-string selection.

``@register("kama_bbands_v1")`` decorates a :class:`BaseStrategy` subclass;
``build_strategy("kama_bbands_v1", params)`` constructs it. New models become
selectable by dropping a file in ``strategies/``, decorating it, and importing
it (see ``strategies/__init__.py``) — zero engine edits.
"""
from __future__ import annotations

from typing import Optional

from .base import BaseStrategy

_REGISTRY: dict[str, type[BaseStrategy]] = {}


def register(name: str):
    """Class decorator: register ``cls`` under ``name`` and stamp ``cls.name``."""
    def _decorator(cls: type[BaseStrategy]) -> type[BaseStrategy]:
        if name in _REGISTRY and _REGISTRY[name] is not cls:
            raise ValueError(f"strategy name already registered: {name!r}")
        cls.name = name
        _REGISTRY[name] = cls
        return cls
    return _decorator


def build_strategy(name: str, params: Optional[dict] = None) -> BaseStrategy:
    """Construct a registered strategy by name."""
    if name not in _REGISTRY:
        raise KeyError(
            f"unknown strategy {name!r}; available: {available()}")
    return _REGISTRY[name](params)


def available() -> list[str]:
    """Sorted list of registered strategy names."""
    return sorted(_REGISTRY)
