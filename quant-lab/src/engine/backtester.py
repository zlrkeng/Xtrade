"""backtester — strategy-AGNOSTIC VectorBT engine (Step 6).

``run(df, signals, config) -> vbt.Portfolio`` wraps
``vbt.Portfolio.from_signals``, wiring entries/exits, percent sizing, the dynamic
trailing stop (``sl_atr_mult * stddev / price``), the take-profit, and
transaction costs. It imports NO concrete strategy — anything that produces a
:class:`SignalSet` runs here unchanged.
"""
from __future__ import annotations

from typing import Optional

import numpy as np
import pandas as pd
import vectorbt as vbt
from vectorbt.portfolio.enums import Direction, SizeType

from ..strategies.base import SignalSet
from .config import BacktestConfig

_DIRECTION = {
    "longonly": Direction.LongOnly,
    "shortonly": Direction.ShortOnly,
    "both": Direction.Both,
}


def _dynamic_sl(signals: SignalSet, close: pd.Series, mult: float) -> Optional[pd.Series]:
    """Per-bar stop fraction = mult * stddev / price (NaN where stddev unseeded)."""
    ind = signals.meta.get("indicators")
    if ind is None or "stddev" not in ind:
        return None
    sd = pd.Series(ind["stddev"].to_numpy(), index=close.index)
    return mult * sd / close


def _run_weights(data, signals: SignalSet, config: BacktestConfig) -> "vbt.Portfolio":
    """Cross-sectional path: rebalance to signed target weights (one grouped,
    cash-sharing portfolio). ``data`` is a MarketData panel; pf.returns() is the
    1-D portfolio return — so the robust optimizer is unaffected."""
    close = data.close
    # NaN = "no order this bar" (hold) -> enables periodic rebalancing; an explicit
    # 0.0 means "rebalance flat". The strategy controls turnover via this.
    weights = signals.weights.reindex(index=close.index, columns=close.columns)
    return vbt.Portfolio.from_orders(
        close=close,
        size=weights,
        size_type=SizeType.TargetPercent,
        direction=Direction.Both,
        cash_sharing=True,
        group_by=True,
        call_seq="auto",          # sell-before-buy on rebalance
        init_cash=config.init_cash,
        fees=config.fees,
        slippage=config.slippage,
        freq=config.freq,
    )


def run(df, signals: SignalSet,
        config: Optional[BacktestConfig] = None) -> "vbt.Portfolio":
    config = config or BacktestConfig()

    # Dispatch: cross-sectional weights -> from_orders; else single-asset signals.
    if signals.weights is not None:
        return _run_weights(df, signals, config)

    # Re-index everything onto the time axis (RangeIndex -> DatetimeIndex).
    idx = pd.DatetimeIndex(df["time"])
    close = pd.Series(df["close"].to_numpy(dtype=float), index=idx, name="close")
    entries = pd.Series(signals.entries.to_numpy(), index=idx)
    exits = pd.Series(signals.exits.to_numpy(), index=idx)
    sl_stop = _dynamic_sl(signals, close, config.sl_atr_mult)

    # Per-bar size (e.g. vol-targeting) overrides the scalar config size.
    if signals.size is not None:
        size_arg = pd.Series(np.asarray(signals.size, dtype=float), index=idx).fillna(0.0)
    else:
        size_arg = config.size

    return vbt.Portfolio.from_signals(
        close=close,
        entries=entries,
        exits=exits,
        init_cash=config.init_cash,
        size=size_arg,
        size_type=SizeType.Percent,
        direction=_DIRECTION[config.direction],
        sl_stop=sl_stop,
        sl_trail=config.sl_trail,
        tp_stop=config.tp_stop,
        fees=config.fees,
        slippage=config.slippage,
        freq=config.freq,
    )


def summary(pf) -> dict:
    """Headline metrics (used for the golden-number parity check)."""
    out = {
        "total_return_pct": float(pf.total_return()) * 100.0,
        "end_value": float(pf.value().iloc[-1]),
    }
    try:
        out["n_trades"] = int(pf.trades.count())
    except Exception:
        out["n_trades"] = None
    return out
