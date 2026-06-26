"""Plug-and-play strategy / signal generators.

Importing this package registers all bundled strategies (via their ``@register``
decorators), so ``build_strategy("kama_bbands_v1")`` works after a single
``import src.strategies``.
"""
from .base import BaseStrategy, SignalSet, crossed_above, crossed_below
from .registry import available, build_strategy, register

# Side-effect imports: register the bundled strategies.
from . import (  # noqa: F401
    jpm_ts_momentum_v1, kama_bbands_v1, kama_bbands_v2, kama_bocpd_v3,
    liquidity_sweep_v1, ts_trend_significance_v1, xs_momentum_v1,
)

__all__ = [
    "BaseStrategy", "SignalSet", "crossed_above", "crossed_below",
    "available", "build_strategy", "register",
]
