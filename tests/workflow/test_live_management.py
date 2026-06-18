"""Tests for the P1.5 live trade-management loop (manage_open_positions).

Hermetic: the LIVE safety gate is pure, and the PAPER orchestration is driven
through a broker stub whose ``manage_trail`` returns a canned BE+partial
decision — so this needs no broker/MT5/temp. The REAL ``TrailingStopManager``
that the loop drives is validated by ``test_trailing_stop`` / ``test_partial_tp``
(and the real paper integration by ``test_paper_trading_e2e``).
"""
from __future__ import annotations

import sys

try:
    from tests._runner import TestRunner        # MULTISCREEN dashboard suite
except ImportError:                              # engine suite
    from tests._helpers import TestRunner

from xtrade.risk.stops import TrailingDecision
from xtrade.workflow.live_management import manage_open_positions


class _FakeBroker:
    """Minimal SimulatedBroker stand-in: one open BUY whose manage_trail returns
    a BE+partial decision at >= +1R (mirrors TrailingStopManager; no file I/O)."""

    def __init__(self):
        self._open = [{"ticket": 1, "signal": "BUY", "entry": 2000.0, "lot": 0.10}]
        self.calls = []

    def list_open(self, paper_log_file=None):
        return self._open

    def manage_trail(self, ticket, *, current_price, swing_highs=None,
                     swing_lows=None, atr=0.0, paper_log_file=None):
        self.calls.append((ticket, current_price))
        if current_price >= 2010.0:                  # +1R: BE -> 2000 + partial 0.05
            return TrailingDecision(new_sl=2000.0, changed=True, reason="BE+PARTIAL",
                                    r_multiple=1.0, partial_close_lot=0.05,
                                    partial_close_price=2010.0)
        return TrailingDecision(new_sl=1990.0, changed=False, reason="HOLD", r_multiple=0.5)


def main() -> int:
    r = TestRunner("live_management")

    # ── LIVE safety gate (pure: returns before any MT5 call) ────────────────
    res = manage_open_positions(mode="LIVE", symbol="GOLDm#", current_price=2010.0,
                                enable_live=False)
    r.case("LIVE gate OFF -> skipped (safety flag), nothing managed",
           condition=(res["skipped"] and res["managed"] == []
                       and "safety flag" in res["reason"]))

    # ── PAPER orchestration: drive manage_trail per open position ───────────
    fb = _FakeBroker()
    res = manage_open_positions(mode="PAPER", broker=fb, current_price=2010.0)
    r.case("PAPER +1R -> 1 position managed (SL->BE + partial booked)",
           condition=(not res["skipped"] and len(res["managed"]) == 1
                       and res["managed"][0]["sl_changed"]
                       and res["managed"][0]["new_sl"] == 2000.0
                       and abs(res["managed"][0]["partial_lot"] - 0.05) < 1e-9))
    r.case("PAPER drives manage_trail once per open ticket",
           condition=(fb.calls == [(1, 2010.0)]))

    fb2 = _FakeBroker()
    res2 = manage_open_positions(mode="PAPER", broker=fb2, current_price=2005.0)
    r.case("PAPER below +1R -> nothing to manage (no SL change, no partial)",
           condition=(not res2["skipped"] and res2["managed"] == []))

    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
