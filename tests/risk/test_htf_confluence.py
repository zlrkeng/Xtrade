"""Tests for the HTF (D1/W1) confluence filter.

We monkey-patch ``detect_market_structure`` inside the htf_confluence
module to inject a known D1 trend. The structure detector itself is
covered by tests/quant/test_smc.py — here we focus on the gate logic.
"""
from __future__ import annotations

import sys

import pandas as pd

from tests._helpers import TestRunner
from xtrade.risk import htf_confluence as htf_mod


# Minimal DataFrame to clear the length guard inside htf_confluence.
def _stub_df(n: int = 40) -> pd.DataFrame:
    return pd.DataFrame({
        "time": pd.date_range("2024-01-01", periods=n, freq="1D"),
        "open": [2000.0] * n, "high": [2010.0] * n,
        "low": [1990.0] * n, "close": [2000.0] * n,
        "tick_volume": [1000] * n,
    })


class _FakeMS:
    """Stand-in for detect_market_structure with a forced trend."""
    def __init__(self, trend: str, strength: int = 60, pattern: str = "HH/HL"):
        self.trend = trend
        self.strength = strength
        self.pattern = pattern

    def __call__(self, df, n: int = 20):
        return {
            "trend": self.trend,
            "pattern": self.pattern,
            "strength": self.strength,
            "swing_highs": [], "swing_lows": [],
            "bos_count": 2, "bos_dir": "BULL" if self.trend == "UP" else "BEAR",
            "choch": False, "phase": "IMPULSE",
        }


def main() -> int:
    r = TestRunner("htf_confluence")
    df = _stub_df()
    original = htf_mod.detect_market_structure

    try:
        # WAIT signal — always allowed (no patching needed)
        v = htf_mod.htf_confluence("WAIT", df)
        r.case("WAIT always allowed", condition=v.allow)

        # BUY + D1 UP → allow
        htf_mod.detect_market_structure = _FakeMS("UP")
        v = htf_mod.htf_confluence("BUY", df)
        r.case("BUY with D1 UP allowed",
               condition=(v.allow and v.d1_trend == "UP"))

        # BUY + D1 DOWN → block
        htf_mod.detect_market_structure = _FakeMS("DOWN", pattern="LL/LH")
        v = htf_mod.htf_confluence("BUY", df)
        r.case("BUY with D1 DOWN blocked",
               condition=(not v.allow and v.d1_trend == "DOWN"
                           and "HTF_BLOCK" in v.reason))

        # SELL + D1 DOWN → allow
        v = htf_mod.htf_confluence("SELL", df)
        r.case("SELL with D1 DOWN allowed",
               condition=(v.allow and v.d1_trend == "DOWN"))

        # SELL + D1 UP → block
        htf_mod.detect_market_structure = _FakeMS("UP")
        v = htf_mod.htf_confluence("SELL", df)
        r.case("SELL with D1 UP blocked",
               condition=(not v.allow and v.d1_trend == "UP"))

        # NEUTRAL — never opposes
        htf_mod.detect_market_structure = _FakeMS("NEUTRAL", pattern="N/A")
        v = htf_mod.htf_confluence("BUY", df)
        r.case("D1 NEUTRAL → BUY allowed", condition=v.allow)
        v = htf_mod.htf_confluence("SELL", df)
        r.case("D1 NEUTRAL → SELL allowed", condition=v.allow)

        # Insufficient daily data → allow (fail-open) — guard runs BEFORE
        # the stub is consulted so this path tests the length guard.
        htf_mod.detect_market_structure = original
        v = htf_mod.htf_confluence("BUY", df.head(3))
        r.case("Insufficient D1 → fail-open allow",
               condition=(v.allow and "INSUFFICIENT" in v.reason))

        # require_w1: BUY + D1 UP but W1 DOWN → block
        # We need different stubs for D1 vs W1. Use a closure that flips
        # based on the call counter — first call is D1, second is W1.
        call_state = {"calls": 0}

        def _alt(df_in, n: int = 20):
            call_state["calls"] += 1
            if call_state["calls"] == 1:
                return _FakeMS("UP")(df_in, n)
            return _FakeMS("DOWN", pattern="LL/LH")(df_in, n)

        htf_mod.detect_market_structure = _alt
        v = htf_mod.htf_confluence("BUY", df, df, require_w1=True)
        r.case("BUY allowed by D1 but blocked by W1",
               condition=(not v.allow and v.w1_trend == "DOWN"))
    finally:
        htf_mod.detect_market_structure = original

    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
