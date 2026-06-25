"""kama_bbands_v2 — KAMA momentum + JPM turning-point hedge (regime-switch).

⚠️ RESULT (2026-06-25): FALSIFIED. Dominated by v1 on AAPL in both a bull
(2023-26) and a bear-inclusive (2021-26) window — cut returns without reducing
drawdown (the single-asset reversion sleeve catches falling knives). Kept as a
documented negative result; NOT a live candidate. See the digest's §7.


From the risk-overlay section of
[[Momentum Strategies Across Asset Classes (JPM Kolanovic)]]: momentum and
reversion fail in *opposite* conditions, so deploy the complementary
mean-reversion factor exactly where momentum fails. We gate on the **Kaufman
Efficiency Ratio (ER)**:

  * **High ER (clean trend)** → KAMA momentum entries (identical to v1).
  * **Low ER (choppy / turning)** → mean-reversion entries (oversold %b bounce).

Exits unify a **trend-break** (cross below KAMA-slow) with an **overbought
exhaustion** exit (%b ≥ pb_exit_high) — the latter doubling as a turning-point
profit-take. Sizing is left to the engine (same as v1) to ISOLATE the hedge's
effect for a clean A/B test. Validate vs v1 head-to-head AND through the
walk-forward OOS gate before trusting any improvement.
"""
from __future__ import annotations

import pandas as pd

from ..indicators.talib_wrappers import (
    bbands_percent_b, efficiency_ratio, kama, stddev,
)
from .base import BaseStrategy, SignalSet, crossed_above, crossed_below
from .registry import register


@register("kama_bbands_v2")
class KamaBBandsHedged(BaseStrategy):
    default_params = {
        # inherited KAMA + %b core (v1)
        "kama_fast": 5, "kama_slow": 24, "bb_period": 10, "bb_nbdev": 2.0,
        "pb_low": 0.10, "pb_high": 0.95,
        # turning-point hedge knobs
        "er_window": 10, "er_threshold": 0.30,   # regime gate (ER > thr ⇒ trend)
        "rev_low": 0.10,                          # oversold %b bounce trigger
        "pb_exit_high": 0.90,                     # overbought exit / reversion target
    }

    def generate_signals(self, df: pd.DataFrame) -> SignalSet:
        p = self.params
        close = df["close"].astype("float64")

        kama_fast = kama(close, p["kama_fast"])
        kama_slow = kama(close, p["kama_slow"])
        pct_b = bbands_percent_b(close, p["bb_period"], p["bb_nbdev"])
        er = efficiency_ratio(close, p["er_window"])
        sd = stddev(close, p["bb_period"])

        trending = (er > p["er_threshold"]).fillna(False)
        choppy = ~trending

        # ── Momentum entry (clean-trend regime): v1 logic, gated by ER ──
        mom_entry = (
            (close > kama_fast)
            & crossed_above(close, kama_fast)
            & (pct_b > p["pb_low"]) & (pct_b < p["pb_high"])
            & trending
        )
        # ── Reversion entry (choppy regime): oversold %b bounce ──
        rev_entry = crossed_above(pct_b, p["rev_low"]) & choppy

        entries = (mom_entry | rev_entry).fillna(False).astype(bool)

        # ── Unified exit: trend break OR overbought exhaustion (turning-point) ──
        exits = (
            crossed_below(close, kama_slow)
            | crossed_above(pct_b, p["pb_exit_high"])
        ).fillna(False).astype(bool)

        indicators = pd.DataFrame({
            "time": df["time"].to_numpy(),
            "close": close.to_numpy(),
            "kama_fast": kama_fast.to_numpy(),
            "kama_slow": kama_slow.to_numpy(),
            "bb_percent_b": pct_b.to_numpy(),
            "efficiency_ratio": er.to_numpy(),
            "trending": trending.to_numpy(),
            "stddev": sd.to_numpy(),
        }, index=df.index)

        return SignalSet(
            entries=entries,
            exits=exits,
            meta={"indicators": indicators, "params": dict(p)},
        )
