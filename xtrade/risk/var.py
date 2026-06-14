"""Risk team — Stage 7+ gap fill.

Historical Value-at-Risk (VaR) and Conditional VaR / Expected Shortfall (CVaR)
over a trade-PnL series.

Conventions:

  * Input `returns` is a list/array of per-trade PnL values (or per-bar
    returns — the math is the same; the unit is whatever you feed in).
  * `confidence=0.95` means the 95 % VaR: the loss threshold that won't
    be exceeded 95 % of the time. Equivalently, the 5th percentile of
    the return distribution.
  * Both functions return a NON-NEGATIVE magnitude. VaR=$200 means the
    expected worst loss at 95 % confidence is $200. If the 5th percentile
    is non-negative (the strategy never loses on the tail), VaR returns 0.

Consumed by `risk/monte_carlo.py` and the dashboard's reporting block.
"""
from __future__ import annotations

from typing import Sequence

import numpy as np


def historical_var(returns: Sequence[float], confidence: float = 0.95) -> float:
    """95 %-VaR by default. Returns a positive loss magnitude.

    >>> historical_var([10, 5, 0, -5, -10, -20, -30], confidence=0.95)
    28.8  # ~ -p5 of the sample
    """
    if returns is None:
        return 0.0
    arr = np.asarray(list(returns), dtype=float)
    if arr.size < 2:
        return 0.0
    alpha = 1.0 - float(confidence)
    threshold = float(np.percentile(arr, alpha * 100.0))
    return float(max(0.0, -threshold))


def historical_cvar(returns: Sequence[float], confidence: float = 0.95) -> float:
    """Expected Shortfall — mean of returns at-or-below the VaR threshold.

    Always >= VaR by construction.
    """
    if returns is None:
        return 0.0
    arr = np.asarray(list(returns), dtype=float)
    if arr.size < 2:
        return 0.0
    alpha = 1.0 - float(confidence)
    threshold = float(np.percentile(arr, alpha * 100.0))
    tail = arr[arr <= threshold]
    if tail.size == 0:
        return 0.0
    return float(max(0.0, -float(np.mean(tail))))


def var_summary(returns: Sequence[float]) -> dict:
    """Convenience: VaR / CVaR at 90 / 95 / 99 % plus distribution stats."""
    arr = np.asarray(list(returns) if returns else [], dtype=float)
    if arr.size < 2:
        return {
            "n": int(arr.size),
            "mean": 0.0, "std": 0.0, "min": 0.0, "max": 0.0,
            "var_90": 0.0, "var_95": 0.0, "var_99": 0.0,
            "cvar_90": 0.0, "cvar_95": 0.0, "cvar_99": 0.0,
        }
    return {
        "n": int(arr.size),
        "mean": float(np.mean(arr)),
        "std": float(np.std(arr, ddof=1)) if arr.size >= 2 else 0.0,
        "min": float(np.min(arr)),
        "max": float(np.max(arr)),
        "var_90": historical_var(arr, 0.90),
        "var_95": historical_var(arr, 0.95),
        "var_99": historical_var(arr, 0.99),
        "cvar_90": historical_cvar(arr, 0.90),
        "cvar_95": historical_cvar(arr, 0.95),
        "cvar_99": historical_cvar(arr, 0.99),
    }
