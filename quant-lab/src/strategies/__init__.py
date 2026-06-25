"""Plug-and-play strategy / signal generators.

Importing this package registers all bundled strategies (via their ``@register``
decorators), so ``build_strategy("kama_bbands_v1")`` works after a single
``import src.strategies``.
"""
from .base import BaseStrategy, SignalSet, crossed_above, crossed_below
from .registry import available, build_strategy, register

# Side-effect import: registers the "kama_bbands_v1" strategy.
from . import kama_bbands_v1  # noqa: F401

__all__ = [
    "BaseStrategy", "SignalSet", "crossed_above", "crossed_below",
    "available", "build_strategy", "register",
]
