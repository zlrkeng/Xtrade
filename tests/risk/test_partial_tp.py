"""Tests for partial-TP / scale-out integrated with TrailingStopManager."""
from __future__ import annotations

import sys

from tests._helpers import TestRunner
from xtrade.risk.stops import TrailingStopManager


def main() -> int:
    r = TestRunner("partial_tp")

    mgr = TrailingStopManager(
        be_trigger_r=1.0, trail_start_r=1.5,
        atr_buffer_mult=0.0,
        partial_tp_r=1.0, partial_tp_fraction=0.5,
        enable_partial_tp=True,
    )
    mgr.register(1, side="BUY", entry=2000.0, initial_sl=1990.0, lot=0.10)

    # +0.5R: no partial yet
    d = mgr.update(1, current_price=2005.0)
    r.case("BUY +0.5R: no partial",
           condition=(d.partial_close_lot == 0.0))

    # +1R: partial TP fires + BE move
    d = mgr.update(1, current_price=2010.0)
    r.case("BUY +1R: partial 0.05 lot at 2010",
           condition=(abs(d.partial_close_lot - 0.05) < 1e-6
                       and abs(d.partial_close_price - 2010.0) < 1e-6))
    r.case("BUY +1R: BE move accompanies partial",
           condition=(d.new_sl == 2000.0))

    # +1.5R: partial does NOT fire again
    d = mgr.update(1, current_price=2015.0)
    r.case("partial fires only once",
           condition=(d.partial_close_lot == 0.0))

    # +2R + swing low at 2007: trails behind it
    d = mgr.update(1, current_price=2020.0, swing_lows=[1995.0, 2007.0])
    r.case("trail continues after partial",
           condition=(abs(d.new_sl - 2007.0) < 1e-6))

    # State exposes remaining lot
    st = mgr.state(1)
    r.case("current_lot reflects remaining after partial",
           condition=(abs(st.current_lot - 0.05) < 1e-6
                       and abs(st.initial_lot - 0.10) < 1e-6))

    # ── SELL side ───────────────────────────────────────────────────────
    mgr2 = TrailingStopManager(
        be_trigger_r=1.0, trail_start_r=1.5,
        atr_buffer_mult=0.0,
        partial_tp_r=1.0, partial_tp_fraction=0.5,
        enable_partial_tp=True,
    )
    mgr2.register(2, side="SELL", entry=2000.0, initial_sl=2010.0, lot=0.20)
    d = mgr2.update(2, current_price=1990.0)
    r.case("SELL +1R: partial 0.10 lot",
           condition=(abs(d.partial_close_lot - 0.10) < 1e-6))
    r.case("SELL +1R: SL to BE 2000",
           condition=(d.new_sl == 2000.0))

    # ── partial DISABLED ───────────────────────────────────────────────
    mgr3 = TrailingStopManager(be_trigger_r=1.0, trail_start_r=1.5,
                                 enable_partial_tp=False)
    mgr3.register(3, side="BUY", entry=2000.0, initial_sl=1990.0, lot=0.10)
    d = mgr3.update(3, current_price=2010.0)
    r.case("partial disabled → no scale-out",
           condition=(d.partial_close_lot == 0.0))

    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
