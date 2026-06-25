"""kama_bbands_v1 — the REFERENCE strategy (Step 4).

Entry (ALL must hold on the bar):
  1. price > KAMA-fast
  2. price crossed above KAMA-fast   (cond 1 is implied by cond 2; both stated
     explicitly per the blueprint)
  3. 0.10 < %b < 0.95
Exit:
  1. price crossed below KAMA-slow

"price" = close. The strategy emits only entries/exits; the dynamic stop
(3·StdDev → %), trailing, TP and sizing are applied by the P5 risk layer, which
reads the indicator frame (incl. ``stddev``) stashed in ``SignalSet.meta``.

Validates the whole pipeline against the ~7493.22 golden number at P5.
Linked from [[strategy_kama_bbands_v1]].
"""
from __future__ import annotations

import pandas as pd

from ..indicators.talib_wrappers import bbands_percent_b, kama, stddev
from .base import BaseStrategy, SignalSet, crossed_above, crossed_below
from .registry import register


@register("kama_bbands_v1")
class KamaBBands(BaseStrategy):
    default_params = {
        "kama_fast": 5,
        "kama_slow": 24,
        "bb_period": 10,
        # Blueprint said "stddev_period=5", but the ~7493 golden number REJECTS
        # nbdev=5 (it makes %b inert). nbdev=2 (industry standard) activates the
        # %b filter and is closest to parity. See [[strategy_kama_bbands_v1]].
        "bb_nbdev": 2.0,
        "pb_low": 0.10,
        "pb_high": 0.95,
    }

    def generate_signals(self, df: pd.DataFrame) -> SignalSet:
        p = self.params
        close = df["close"].astype("float64")

        kama_fast = kama(close, p["kama_fast"])
        kama_slow = kama(close, p["kama_slow"])
        pct_b = bbands_percent_b(close, p["bb_period"], p["bb_nbdev"])
        sd = stddev(close, p["bb_period"])

        # ── Entry: above-fast AND crossed-above-fast AND %b in band ──
        above_fast = close > kama_fast
        cross_up_fast = crossed_above(close, kama_fast)
        pb_in_band = (pct_b > p["pb_low"]) & (pct_b < p["pb_high"])
        entries = (above_fast & cross_up_fast & pb_in_band).fillna(False).astype(bool)

        # ── Exit: crossed below slow ──
        exits = crossed_below(close, kama_slow).fillna(False).astype(bool)

        indicators = pd.DataFrame({
            "time": df["time"].to_numpy(),
            "close": close.to_numpy(),
            "kama_fast": kama_fast.to_numpy(),
            "kama_slow": kama_slow.to_numpy(),
            "bb_percent_b": pct_b.to_numpy(),
            "stddev": sd.to_numpy(),
        }, index=df.index)

        return SignalSet(
            entries=entries,
            exits=exits,
            meta={"indicators": indicators, "params": dict(p)},
        )
