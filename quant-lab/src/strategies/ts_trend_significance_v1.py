"""ts_trend_significance_v1 — linear-trend t-statistic "sparse" momentum.

✅ RESULT (2026-06-25): KEEPER (conditional). On AAPL 2021-26 it trades 6x less
than KAMA v1 with near cost-immunity (Sharpe 0.52 gross -> 0.50 net@5bp). It loses
to KAMA on cheap/liquid execution but WINS above ~12-15bp/side (at 40bp KAMA is
net-negative, this holds Sharpe 0.35). The right tool for spread-heavy / illiquid
/ small-account execution (e.g. live MT5 gold/FX). See the digest §6.


From [[Improving TSMOM - Volatility Estimators and Trading Signals (Baltas Kosowski)]].
Instead of the noisy sign-of-past-return signal, fit a linear trend to the
(log) price path over a lookback and trade ONLY when the slope is **statistically
significant** (|t-stat| > c) — "sparse trading", which cuts turnover ~⅔ at ~same
gross Sharpe, so it should win NET of costs. Long-flat adaptation for our
long-only engine: long on a significant up-trend, flat otherwise.

Sizing uses the **Yang–Zhang** range volatility (more efficient than return-based
std), emitted per-bar via ``SignalSet.size`` (vol-targeting). Pure numpy/scipy —
lean-mandate compliant.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..indicators.talib_wrappers import stddev
from ..indicators.volatility import yang_zhang
from .base import BaseStrategy, SignalSet
from .registry import register


def _trend_tstat(y: np.ndarray) -> float:
    """t-statistic of the OLS slope of y on time (0..L-1)."""
    L = y.size
    if L <= 2:
        return 0.0
    x = np.arange(L, dtype=float)
    xm = x.mean()
    sxx = ((x - xm) ** 2).sum()
    if sxx <= 0.0:
        return 0.0
    beta = ((x - xm) * (y - y.mean())).sum() / sxx
    resid = y - (y.mean() + beta * (x - xm))
    sse = (resid ** 2).sum()
    if sse <= 0.0:
        return 0.0
    se_beta = np.sqrt(sse / (L - 2) / sxx)
    return float(beta / se_beta) if se_beta > 0 else 0.0


@register("ts_trend_significance_v1")
class TsTrendSignificance(BaseStrategy):
    default_params = {
        "lookback": 60,            # trend regression window (~3 months)
        "t_threshold": 2.0,        # |t-stat| significance gate (~95%)
        "vol_window": 21,          # Yang-Zhang window
        "target_ann_vol": 0.15,    # vol target for inverse-vol sizing
        "max_size": 1.0,
        "ann_factor": 252,
    }

    def generate_signals(self, df: pd.DataFrame) -> SignalSet:
        p = self.params
        close = df["close"].astype("float64")
        logp = np.log(close)

        # ── linear-trend t-statistic over the lookback ──
        tstat = logp.rolling(p["lookback"]).apply(_trend_tstat, raw=True)

        # ── sparse long-flat signal: long only on a SIGNIFICANT up-trend ──
        long_state = (tstat > p["t_threshold"]).fillna(False)
        prev = long_state.shift(1).fillna(False)
        entries = (long_state & ~prev).astype(bool)
        exits = (~long_state & prev).astype(bool)

        # ── Yang-Zhang vol-targeting size ──
        yz = yang_zhang(df["open"].astype(float), df["high"].astype(float),
                        df["low"].astype(float), close,
                        window=p["vol_window"], ann_factor=p["ann_factor"])
        size = (p["target_ann_vol"] / yz).clip(upper=p["max_size"]).fillna(0.0)

        sd = stddev(close, p["vol_window"])   # for the engine trailing-SL overlay

        indicators = pd.DataFrame({
            "time": df["time"].to_numpy(),
            "close": close.to_numpy(),
            "trend_tstat": tstat.to_numpy(),
            "yz_vol": yz.to_numpy(),
            "size": size.to_numpy(),
            "stddev": sd.to_numpy(),
        }, index=df.index)

        return SignalSet(
            entries=entries,
            exits=exits,
            size=size,
            meta={"indicators": indicators, "params": dict(p)},
        )
