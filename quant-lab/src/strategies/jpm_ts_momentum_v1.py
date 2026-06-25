"""jpm_ts_momentum_v1 — Absolute (time-series) momentum + vol-targeting.

From [[Momentum Strategies Across Asset Classes (JPM Kolanovic)]]. The signal is
the report's **Absolute momentum**: the sign of the trailing-L return. We
implement the **long-flat** form — long when the trend is up, flat (cash)
otherwise — which the report describes as the risky-vs-risk-free special case of
absolute momentum, and which fits our long-only single-asset engine cleanly.

Sizing applies the report's **inverse-vol / volatility-targeting** idea, adapted
to one asset: position fraction = target_vol / realized_vol (capped), emitted
per-bar through ``SignalSet.size`` so high-vol regimes are de-risked.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..indicators.talib_wrappers import stddev
from .base import BaseStrategy, SignalSet
from .registry import register


@register("jpm_ts_momentum_v1")
class JpmTsMomentum(BaseStrategy):
    default_params = {
        "lookback": 126,         # trailing-return window (~6 months daily)
        "vol_window": 63,        # realized-vol window for sizing (~3 months)
        "target_ann_vol": 0.15,  # annualized vol target (inverse-vol sizing)
        "max_size": 1.0,         # cap on position fraction (no leverage by default)
        "ann_factor": 252,       # trading days / year
    }

    def generate_signals(self, df: pd.DataFrame) -> SignalSet:
        p = self.params
        close = df["close"].astype("float64")

        # ── Absolute (time-series) momentum: sign of trailing-L return ──
        trailing_ret = close / close.shift(p["lookback"]) - 1.0
        long_state = trailing_ret > 0.0                       # up-trend ⇒ long
        prev = long_state.shift(1).fillna(False)
        entries = (long_state & ~prev).fillna(False).astype(bool)
        exits = (~long_state & prev).fillna(False).astype(bool)

        # ── Vol-targeting / inverse-vol sizing ──
        daily_ret = close.pct_change()
        realized_vol = daily_ret.rolling(p["vol_window"]).std() * np.sqrt(p["ann_factor"])
        size = (p["target_ann_vol"] / realized_vol).clip(upper=p["max_size"]).fillna(0.0)

        # price-level stddev so the engine's dynamic trailing-SL overlay works
        sd = stddev(close, p["vol_window"])

        indicators = pd.DataFrame({
            "time": df["time"].to_numpy(),
            "close": close.to_numpy(),
            "trailing_ret": trailing_ret.to_numpy(),
            "realized_vol": realized_vol.to_numpy(),
            "size": size.to_numpy(),
            "stddev": sd.to_numpy(),
        }, index=df.index)

        return SignalSet(
            entries=entries,
            exits=exits,
            size=size,
            meta={"indicators": indicators, "params": dict(p)},
        )
