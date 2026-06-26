"""liquidity_sweep_v1 — SMC "stop-hunt / liquidity sweep" reversal (mean-reversion).

⚠️ RESULT (EURUSD daily, robust WFA): FALSIFIED — and robustly ANTI-predictive.
Stitched-OOS Sharpe -1.75 (zero) / -1.98 (20bp), 0/7 folds positive. The retail
"stop-hunt reversal" narrative is BACKWARDS on daily FX: price CONTINUES through
swept levels. The inverse (follow the breakout) is +2.06 Sharpe GROSS (MaxDD only
-3.5%) — a real continuation effect — but is ENTIRELY consumed by costs (nets
~0.0 Sharpe at 20bp; too high turnover). Net-untradeable in EITHER direction on
daily FX. Caveat: SMC sweeps are an INTRADAY concept; daily bars aren't their
native habitat (needs intraday data for a fair test). Kept as a documented
negative result + the anti-edge/continuation finding.



The first NON-momentum strategy: institutional rigor applied to a retail Smart
Money Concept. Strictly causal, objective, OHLC-only — no manual zones, no
BOS/CHoCH, no premium/discount (see the Library_Index "Price Action" triage).

Rules (approved):
  * Swing high/low = fractal pivot over ``swing_k`` bars each side (confirmed
    swing_k bars later — causal). SH_t / SL_t = most recent confirmed pivot
    high/low within lookback ``lookback_w``.
  * SSL sweep -> LONG:  low_t < SL_t AND close_t > SL_t  (failed breakdown / stops hunted).
  * BSL sweep -> SHORT: high_t > SH_t AND close_t < SH_t (failed breakout).
  * Invalidation stop: close beyond the sweep bar's extreme.
  * Target: the OPPOSITE liquidity (long -> SH; short -> SL), if it's beyond entry.
  * Time stop: flat after ``max_hold`` bars.

Long/short via the ``weights`` path (single-asset MarketData -> from_orders);
NaN between state changes = hold (minimal turnover).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .base import BaseStrategy, SignalSet
from .registry import register


@register("liquidity_sweep_v1")
class LiquiditySweep(BaseStrategy):
    default_params = {
        "swing_k": 2,        # pivot lookback each side
        "lookback_w": 20,    # how far back a swing level stays valid
        "max_hold": 10,      # time stop (bars)
        "target_w": 1.0,     # position size (fraction); sign sets long/short
    }

    def generate_signals(self, data) -> SignalSet:
        p = self.params
        s = data.symbols[0]
        high = data.high[s].to_numpy(dtype=float)
        low = data.low[s].to_numpy(dtype=float)
        close = data.close[s].to_numpy(dtype=float)
        n = close.size
        k, W, mh, tw = p["swing_k"], p["lookback_w"], p["max_hold"], p["target_w"]

        # fractal pivots (strict)
        is_ph = np.zeros(n, dtype=bool)
        is_pl = np.zeros(n, dtype=bool)
        for i in range(k, n - k):
            if high[i] > high[i - k:i].max() and high[i] > high[i + 1:i + k + 1].max():
                is_ph[i] = True
            if low[i] < low[i - k:i].min() and low[i] < low[i + 1:i + k + 1].min():
                is_pl[i] = True

        w = np.full(n, np.nan)
        pos = 0
        stop = target = 0.0
        held = 0
        last_ph_i = last_pl_i = -10**9
        last_ph = last_pl = np.nan

        for t in range(n):
            j = t - k                                   # pivot at j is confirmed now
            if j >= 0:
                if is_ph[j]:
                    last_ph_i, last_ph = j, high[j]
                if is_pl[j]:
                    last_pl_i, last_pl = j, low[j]
            SH = last_ph if (t - last_ph_i) <= W else np.nan
            SL = last_pl if (t - last_pl_i) <= W else np.nan

            if pos == 0:
                if SL == SL and low[t] < SL and close[t] > SL:        # SSL sweep -> long
                    pos, held = 1, 0
                    stop = low[t]
                    target = SH if (SH == SH and SH > close[t]) else np.inf
                    w[t] = +tw
                elif SH == SH and high[t] > SH and close[t] < SH:      # BSL sweep -> short
                    pos, held = -1, 0
                    stop = high[t]
                    target = SL if (SL == SL and SL < close[t]) else -np.inf
                    w[t] = -tw
            else:
                held += 1
                if pos == 1:
                    hit = close[t] < stop or high[t] >= target
                else:
                    hit = close[t] > stop or low[t] <= target
                if hit or held >= mh:
                    w[t] = 0.0
                    pos = 0

        return SignalSet(weights=pd.DataFrame({s: w}, index=data.time),
                         meta={"params": dict(p)})
