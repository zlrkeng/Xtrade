"""Tests for the dynamic regime-confidence entry gate."""
from __future__ import annotations

import sys

from tests._helpers import TestRunner
from xtrade.risk.regime import (
    detect_volatility_regime, regime_entry_gate, regime_min_confidence,
)


def main() -> int:
    r = TestRunner("regime_gate")

    r.case("regime LOW maps to scale 0.7",
           got=detect_volatility_regime(0, 10), expected=["LOW", 0.7])
    r.case("regime NORMAL maps to scale 1.0",
           got=detect_volatility_regime(0, 50), expected=["NORMAL", 1.0])
    r.case("regime HIGH maps to scale 1.5",
           got=detect_volatility_regime(0, 75), expected=["HIGH", 1.5])
    r.case("regime EXTREME maps to scale 2.0",
           got=detect_volatility_regime(0, 95), expected=["EXTREME", 2.0])

    r.case("min conf LOW=60",     got=regime_min_confidence("LOW"),     expected=60)
    r.case("min conf NORMAL=65",  got=regime_min_confidence("NORMAL"),  expected=65)
    r.case("min conf HIGH=72",    got=regime_min_confidence("HIGH"),    expected=72)
    r.case("min conf EXTREME=85", got=regime_min_confidence("EXTREME"), expected=85)

    # Confidence below regime threshold should be blocked.
    allow, reason, thr = regime_entry_gate(70, "EXTREME")
    r.case("EXTREME: conf 70 rejected", condition=(not allow and thr == 85))

    allow, reason, thr = regime_entry_gate(86, "EXTREME")
    r.case("EXTREME: conf 86 allowed", condition=(allow and thr == 85))

    allow, reason, thr = regime_entry_gate(66, "NORMAL")
    r.case("NORMAL: conf 66 allowed", condition=(allow and thr == 65))

    allow, reason, thr = regime_entry_gate(64, "NORMAL")
    r.case("NORMAL: conf 64 rejected", condition=(not allow))

    allow, reason, thr = regime_entry_gate(95, "EXTREME", news_status="CAUTION")
    r.case("EXTREME + news CAUTION -> hard pause",
           condition=(not allow and "REGIME_PAUSE" in reason))

    # Base override shifts the band but keeps the regime delta intact.
    r.case("base 70 shifts EXTREME -> 90",
           got=regime_min_confidence("EXTREME", base=70), expected=90)
    r.case("base 70 shifts LOW -> 65",
           got=regime_min_confidence("LOW", base=70), expected=65)

    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
