"""Tests for the structure-based TrailingStopManager."""
from __future__ import annotations

import sys

from tests._helpers import TestRunner
from xtrade.risk.stops import TrailingStopManager, extract_swings


def main() -> int:
    r = TestRunner("trailing_stop")

    # ── BUY scenario ─────────────────────────────────────────────────────
    mgr = TrailingStopManager(be_trigger_r=1.0, trail_start_r=1.5,
                                atr_buffer_mult=0.0)
    mgr.register(1, side="BUY", entry=2000.0, initial_sl=1990.0)  # 10$ risk

    # +0.5R: nothing changes.
    d = mgr.update(1, current_price=2005.0)
    r.case("BUY +0.5R: SL unchanged",
           condition=(not d.changed and abs(d.new_sl - 1990.0) < 1e-6))

    # +1R: snap to break-even.
    d = mgr.update(1, current_price=2010.0)
    r.case("BUY +1R: SL -> BE",
           condition=(d.changed and abs(d.new_sl - 2000.0) < 1e-6
                       and d.r_multiple >= 1.0))

    # +2R with a fresh swing low at 2007 -> trail behind it.
    d = mgr.update(1, current_price=2020.0, swing_lows=[1995.0, 2007.0])
    r.case("BUY +2R: trail behind swing low 2007",
           condition=(d.changed and abs(d.new_sl - 2007.0) < 1e-6))

    # If price retraces, SL must NOT loosen.
    d = mgr.update(1, current_price=2015.0, swing_lows=[1995.0, 2007.0])
    r.case("BUY: SL does not loosen on retrace",
           condition=(abs(d.new_sl - 2007.0) < 1e-6))

    # ── SELL scenario ────────────────────────────────────────────────────
    mgr2 = TrailingStopManager(be_trigger_r=1.0, trail_start_r=1.5,
                                 atr_buffer_mult=0.0)
    mgr2.register(2, side="SELL", entry=2000.0, initial_sl=2010.0)

    d = mgr2.update(2, current_price=1995.0)
    r.case("SELL +0.5R: SL unchanged",
           condition=(not d.changed))

    d = mgr2.update(2, current_price=1990.0)
    r.case("SELL +1R: SL -> BE",
           condition=(abs(d.new_sl - 2000.0) < 1e-6))

    d = mgr2.update(2, current_price=1980.0, swing_highs=[1993.0, 2005.0])
    # 2005 > entry + risk (2010) is false -> 2005 is inside [1980, 2010] -> eligible.
    # 1993 is below 1980? No — 1993 > 1980. So highs above 1980 and below 2010:
    # both qualify, min = 1993.
    r.case("SELL +2R: trail behind swing high 1993",
           condition=(abs(d.new_sl - 1993.0) < 1e-6))

    # ── extract_swings helper ───────────────────────────────────────────
    ms = {
        "swing_highs": [{"price": 2010}, {"price": 2020}, {"price": 2030}],
        "swing_lows":  [{"price": 1990}, {"price": 1995}, {"price": 2000}],
    }
    highs, lows = extract_swings(ms, last_n=2)
    r.case("extract_swings highs last_n=2",
           got=highs, expected=[2020.0, 2030.0])
    r.case("extract_swings lows last_n=2",
           got=lows, expected=[1995.0, 2000.0])

    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
