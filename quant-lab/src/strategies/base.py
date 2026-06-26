"""BaseStrategy + SignalSet — the plug-and-play strategy seam.

Contract:  ``BaseStrategy(params).generate_signals(df) -> SignalSet``

``df`` is the canonical OHLCV frame from :mod:`src.data` (RangeIndex; ``time``
as a column). ``SignalSet`` carries boolean ``entries`` / ``exits`` Series
(index-aligned to ``df``), plus optional per-bar ``sl_stop`` / ``tp_stop`` /
``size`` arrays (populated by the P5 risk layer, not the strategy). The engine
consumes a ``SignalSet`` and never imports a concrete strategy — that is the cut
between Step 4 (signals) and Step 6 (execution).
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Optional

import pandas as pd


@dataclass
class SignalSet:
    """The strategy→engine payload.

    Two execution modes (the engine dispatches on which is populated):
      * **single-asset** — boolean ``entries``/``exits`` (+ optional ``sl_stop`` /
        ``tp_stop`` / ``size``) ⇒ ``vbt.Portfolio.from_signals``.
      * **cross-sectional** — a 2-D ``weights`` frame (time × assets, signed target
        portfolio weights) ⇒ ``vbt.Portfolio.from_orders`` (target-percent).
    """

    entries: Optional[pd.Series] = None
    exits: Optional[pd.Series] = None
    sl_stop: Optional[pd.Series] = None   # per-bar stop as a FRACTION (e.g. 0.03)
    tp_stop: Optional[pd.Series] = None   # per-bar take-profit as a fraction
    size: Optional[pd.Series] = None
    #: cross-sectional target weights (time × assets); long +, short −.
    weights: Optional[pd.DataFrame] = None
    #: free-form context — indicators frame, resolved params, etc.
    meta: dict = field(default_factory=dict)


class BaseStrategy(ABC):
    """Implement :meth:`generate_signals`; register via ``@register("name")``."""

    #: set by the registry decorator.
    name: str = "base"
    #: strategy-specific defaults; merged with caller overrides at construction.
    default_params: dict = {}

    def __init__(self, params: Optional[dict] = None) -> None:
        self.params: dict = {**self.default_params, **(params or {})}

    @abstractmethod
    def generate_signals(self, df: pd.DataFrame) -> SignalSet:
        ...


# ─── crossover primitives (generic, unit-testable) ───────────────────────────

def crossed_above(a: pd.Series, b) -> pd.Series:
    """True on the bar where ``a`` crosses from ≤ ``b`` to > ``b``.

    ``b`` may be a scalar level or another Series. NaN at either edge → False.
    """
    a_prev = a.shift(1)
    b_now = b
    b_prev = b.shift(1) if isinstance(b, pd.Series) else b
    return ((a > b_now) & (a_prev <= b_prev)).fillna(False)


def crossed_below(a: pd.Series, b) -> pd.Series:
    """True on the bar where ``a`` crosses from ≥ ``b`` to < ``b``."""
    a_prev = a.shift(1)
    b_now = b
    b_prev = b.shift(1) if isinstance(b, pd.Series) else b
    return ((a < b_now) & (a_prev >= b_prev)).fillna(False)
