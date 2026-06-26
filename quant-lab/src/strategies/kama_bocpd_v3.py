"""kama_bocpd_v3 — KAMA momentum + Bayesian-changepoint regime FILTER.

⚠️ RESULT (2026-06-25): FALSIFIED. On AAPL 2021-26 (bear-inclusive), dominated by
v1 (Sharpe 0.57 vs 0.70) and — like v2 — did NOT reduce drawdown (-16.3% vs
-15.2%). The BOCPD detector itself is sound (validated: it spikes at regime
changes); the OVERLAY fails for structural reasons: (1) causal detection lags the
break, so exits lock in losses and miss the recovery; (2) it's redundant with
KAMA's own adaptivity + the 3xStdDev trailing stop; (3) single-asset long-flat ⇒
a filter can only cut exposure, which just trims return on an up-drifting asset.
Closes the single-asset turning-point-overlay thread (2 detectors, all fail).
Kept as a documented negative result; the BOCPD indicator is reusable infra.


The principled retry of the turning-point overlay. v2 failed because its
Efficiency-Ratio gate was a crude detector AND it added a reversion sleeve that
caught falling knives. v3 fixes BOTH:

  * Detector: a pure-numpy/scipy **Bayesian Online Changepoint Detection**
    severity score (``src.indicators.bocpd``) — P(run-length ≤ w).
  * Use it as a **defensive filter only** (NO reversion sleeve): gate out KAMA
    momentum entries when a regime change is detected, and exit if one fires
    while in a position.

Sizing stays on the engine default (same as v1) to isolate the filter's effect.
Lean-mandate compliant: no TensorFlow / PyTorch / gpflow.
"""
from __future__ import annotations

import pandas as pd

from ..indicators.bocpd import changepoint_score
from ..indicators.talib_wrappers import bbands_percent_b, kama, stddev
from .base import BaseStrategy, SignalSet, crossed_above, crossed_below
from .registry import register


@register("kama_bocpd_v3")
class KamaBocpd(BaseStrategy):
    default_params = {
        # KAMA + %b core (v1)
        "kama_fast": 5, "kama_slow": 24, "bb_period": 10, "bb_nbdev": 2.0,
        "pb_low": 0.10, "pb_high": 0.95,
        # BOCPD regime filter
        "hazard_lambda": 250.0, "short_window": 21,
        "cp_enter_max": 0.50,   # block entries when changepoint score exceeds this
        "cp_exit": 0.70,        # exit if score exceeds this while in a position
    }

    def generate_signals(self, df: pd.DataFrame) -> SignalSet:
        p = self.params
        close = df["close"].astype("float64")

        kama_fast = kama(close, p["kama_fast"])
        kama_slow = kama(close, p["kama_slow"])
        pct_b = bbands_percent_b(close, p["bb_period"], p["bb_nbdev"])
        sd = stddev(close, p["bb_period"])
        cp = changepoint_score(close, hazard_lambda=p["hazard_lambda"],
                               short_window=p["short_window"])

        calm = cp <= p["cp_enter_max"]   # regime stable enough to trust momentum

        # ── Entry: v1 KAMA momentum, GATED by a calm regime ──
        entries = (
            (close > kama_fast)
            & crossed_above(close, kama_fast)
            & (pct_b > p["pb_low"]) & (pct_b < p["pb_high"])
            & calm
        ).fillna(False).astype(bool)

        # ── Exit: trend break OR a detected regime change (de-risk) ──
        exits = (
            crossed_below(close, kama_slow)
            | (cp > p["cp_exit"])
        ).fillna(False).astype(bool)

        indicators = pd.DataFrame({
            "time": df["time"].to_numpy(),
            "close": close.to_numpy(),
            "kama_fast": kama_fast.to_numpy(),
            "kama_slow": kama_slow.to_numpy(),
            "bb_percent_b": pct_b.to_numpy(),
            "cp_score": cp.to_numpy(),
            "stddev": sd.to_numpy(),
        }, index=df.index)

        return SignalSet(
            entries=entries,
            exits=exits,
            meta={"indicators": indicators, "params": dict(p)},
        )
