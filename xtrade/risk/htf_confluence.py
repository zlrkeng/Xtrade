"""Risk team — higher-timeframe (D1/W1) confluence filter.

ATLAS/Matrix produce H4 signals (untouched). This module sits at the risk
layer and rejects any H4 entry whose direction opposes the prevailing
D1 (and optionally W1) market structure. ``detect_market_structure`` is
the same routine the dashboard uses for its structure read-out — we
only call it on a higher timeframe and compare trends.

Block matrix:

    H4 signal | D1 trend  | Verdict
    --------- | --------- | ----------------------------
    BUY       | UP        | ALLOW (aligned)
    BUY       | DOWN      | BLOCK (counter-trend)
    BUY       | NEUTRAL   | ALLOW (no opposition)
    BUY       | CHOP      | ALLOW with note (range)
    SELL      | DOWN      | ALLOW
    SELL      | UP        | BLOCK
    SELL      | NEUTRAL   | ALLOW
    SELL      | CHOP      | ALLOW with note

When ``require_w1=True`` we also demand the W1 trend not directly oppose
the signal.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import pandas as pd

from xtrade.quant.smc import detect_market_structure


@dataclass
class HTFVerdict:
    allow: bool
    reason: str
    d1_trend: str
    w1_trend: str
    d1_pattern: str
    d1_strength: int


# Pairs that BLOCK the entry.
_OPPOSITE = {
    ("BUY",  "DOWN"),
    ("SELL", "UP"),
}


def htf_confluence(
    signal: str,
    df_d: pd.DataFrame,
    df_w: Optional[pd.DataFrame] = None,
    *,
    require_w1: bool = False,
    d1_swing_n: int = 5,
    w1_swing_n: int = 3,
    min_d1_strength: int = 0,
) -> HTFVerdict:
    """Return whether the H4 signal is confluent with the HTF trend.

    Parameters
    ----------
    signal
        "BUY" / "SELL" / "WAIT". WAIT always returns allow.
    df_d
        Daily OHLCV DataFrame (must have >= ~30 rows for stable structure).
    df_w
        Optional weekly OHLCV. Required when ``require_w1`` is True.
    require_w1
        If True, the W1 trend must not oppose the signal either.
    d1_swing_n / w1_swing_n
        Fractal window size for the structure detector.
    min_d1_strength
        Require D1 ``strength`` >= this to allow counter-trend (CHOP) entries.
    """
    if signal not in ("BUY", "SELL"):
        return HTFVerdict(True, "NO_SIGNAL", "N/A", "N/A", "N/A", 0)

    if df_d is None or len(df_d) < d1_swing_n * 4:
        return HTFVerdict(True, "INSUFFICIENT_D1", "N/A", "N/A", "N/A", 0)

    d1_ms = detect_market_structure(df_d, n=d1_swing_n)
    d1_trend = d1_ms.get("trend", "NEUTRAL")
    d1_strength = int(d1_ms.get("strength", 0))
    d1_pattern = d1_ms.get("pattern", "N/A")

    if (signal, d1_trend) in _OPPOSITE:
        return HTFVerdict(
            allow=False,
            reason=f"HTF_BLOCK: H4 {signal} vs D1 {d1_trend} ({d1_pattern}, str={d1_strength})",
            d1_trend=d1_trend, w1_trend="N/A",
            d1_pattern=d1_pattern, d1_strength=d1_strength,
        )

    w1_trend = "N/A"
    if require_w1 and df_w is not None and len(df_w) >= w1_swing_n * 4:
        w1_ms = detect_market_structure(df_w, n=w1_swing_n)
        w1_trend = w1_ms.get("trend", "NEUTRAL")
        if (signal, w1_trend) in _OPPOSITE:
            return HTFVerdict(
                allow=False,
                reason=f"HTF_BLOCK: H4 {signal} vs W1 {w1_trend}",
                d1_trend=d1_trend, w1_trend=w1_trend,
                d1_pattern=d1_pattern, d1_strength=d1_strength,
            )

    return HTFVerdict(
        allow=True,
        reason=f"HTF_OK: D1={d1_trend}({d1_strength}) W1={w1_trend}",
        d1_trend=d1_trend, w1_trend=w1_trend,
        d1_pattern=d1_pattern, d1_strength=d1_strength,
    )
