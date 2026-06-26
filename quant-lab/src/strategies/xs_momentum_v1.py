"""xs_momentum_v1 — TRUE cross-sectional momentum (the JPM redemption).

✅ RESULT (2026-06-25): KEEPER — the FIRST strategy to survive the robust
walk-forward gate. On the 4-asset macro basket (XAUUSD/EURUSD/GBPUSD/USDJPY,
2021-26), robustly tuned: stitched-OOS Sharpe ~0.76 zero-cost AND ~0.77 net of
~20bp FX/gold cost (cost-immune; 5/7 folds positive, MaxDD ~-6%). Confirms the
session's recurring lesson: the momentum edge is a diversified cross-asset /
long-short effect — it failed every single-asset test but holds cross-sectional.
See JPM digest section 8.



The diversified, long/short version of [[Momentum Strategies Across Asset Classes
(JPM Kolanovic)]] that single-asset momentum could never express. At each
(periodic) rebalance:
  1. rank the basket by trailing-L return,
  2. go LONG the top ``n_side`` / SHORT the bottom ``n_side``,
  3. weight each leg by **inverse Yang–Zhang volatility** (the estimator we built),
  4. scale so gross exposure = ``target_gross`` (dollar-neutral: long +, short −).

Outputs a 2-D ``weights`` frame (time × assets) — NaN between rebalances so the
engine's ``from_orders`` path holds positions (periodic, low-turnover) rather
than rebalancing daily. Runs on a :class:`MarketData` panel.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..indicators.volatility import yang_zhang
from .base import BaseStrategy, SignalSet
from .registry import register


@register("xs_momentum_v1")
class XsMomentum(BaseStrategy):
    default_params = {
        "lookback": 63,        # trailing-return window (~3 months)
        "n_side": 2,           # assets long and short (4-asset basket -> 2/2)
        "vol_window": 21,      # Yang–Zhang window
        "rebal_days": 21,      # rebalance frequency (~monthly)
        "target_gross": 1.0,   # sum of |weights| at rebalance
    }

    def generate_signals(self, data) -> SignalSet:
        p = self.params
        close = data.close                       # time x assets
        syms = list(data.symbols)
        L, ns = p["lookback"], p["n_side"]

        trailing = close / close.shift(L) - 1.0  # cross-sectional momentum
        vol = pd.DataFrame({
            s: yang_zhang(data.open[s], data.high[s], data.low[s], close[s],
                          window=p["vol_window"])
            for s in syms
        })

        W = pd.DataFrame(np.nan, index=close.index, columns=close.columns)
        n = len(close)
        for t in range(L, n, p["rebal_days"]):
            r_t, v_t = trailing.iloc[t], vol.iloc[t]
            if r_t.isna().any() or v_t.isna().any() or (v_t <= 0).any():
                continue
            order = r_t.sort_values()             # ascending momentum
            shorts, longs = order.index[:ns], order.index[-ns:]
            w = pd.Series(0.0, index=close.columns)
            inv_l, inv_s = 1.0 / v_t[longs], 1.0 / v_t[shorts]
            w[longs] = inv_l / inv_l.sum()         # long leg sums to +1
            w[shorts] = -(inv_s / inv_s.sum())     # short leg sums to −1
            W.iloc[t] = (w * (p["target_gross"] / 2.0)).to_numpy()  # gross = target_gross

        return SignalSet(weights=W, meta={"params": dict(p)})
