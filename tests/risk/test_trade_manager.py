"""Golden tests for the pure TradeManager decision core (P1).

Verifies the textbook exit rules — TP1 partial, stop-to-break-even, swing
trailing — and the pyramiding guard, with no broker / MT5 / I/O. ``trade_manager``
is in the unified MUST_MATCH core, so these run identically in both trees.
"""
from __future__ import annotations

import sys

try:
    from tests._runner import TestRunner        # MULTISCREEN dashboard suite
except ImportError:                              # engine suite
    from tests._helpers import TestRunner

from xtrade.risk.trade_manager import (
    ManagedPosition, MarketCtx,
    MOVE_SL, PARTIAL_CLOSE, TRAIL_SL,
    classify_entry, plan_management,
)

CFG = dict(tp1_close_fraction=0.5, move_to_be=True, be_offset=0.0,
           trail_enabled=True, trail_atr_mult=0.5)


def _kinds(actions):
    return [a.kind for a in actions]


def main() -> int:
    r = TestRunner("trade_manager")

    # ── Rule 1 + 2: TP1 partial -> break-even ───────────────────────────────
    buy = ManagedPosition(direction="BUY", entry=2000.0, sl=1990.0, lot=1.0, tp1=2010.0)
    r.case("BUY: price below TP1 -> no actions",
           condition=(plan_management(buy, MarketCtx(price=2005.0), **CFG) == []))

    plan = plan_management(buy, MarketCtx(price=2010.0), **CFG)
    r.case("BUY: TP1 hit -> [PARTIAL_CLOSE, MOVE_SL]",
           condition=(_kinds(plan) == [PARTIAL_CLOSE, MOVE_SL]))
    r.case("BUY: TP1 closes 0.5 at the TP1 price",
           condition=(plan[0].fraction == 0.5 and plan[0].price == 2010.0))
    r.case("BUY: BE moves stop to entry",
           condition=(plan[1].kind == MOVE_SL and plan[1].price == 2000.0))

    sell = ManagedPosition(direction="SELL", entry=2000.0, sl=2010.0, lot=1.0, tp1=1990.0)
    plan = plan_management(sell, MarketCtx(price=1990.0), **CFG)
    r.case("SELL: TP1 hit -> [PARTIAL_CLOSE, MOVE_SL], BE at entry",
           condition=(_kinds(plan) == [PARTIAL_CLOSE, MOVE_SL] and plan[1].price == 2000.0))

    # ── Idempotency: a booked TP1 is never re-emitted ───────────────────────
    buy_tp1 = ManagedPosition(direction="BUY", entry=2000.0, sl=1990.0, lot=0.5, tp1=2010.0,
                              tp1_done=True, be_done=False)
    r.case("BUY: TP1 already done -> only MOVE_SL (no second partial)",
           condition=(_kinds(plan_management(buy_tp1, MarketCtx(price=2012.0), **CFG)) == [MOVE_SL]))

    # ── BE never loosens the stop ───────────────────────────────────────────
    buy_be_above = ManagedPosition(direction="BUY", entry=2000.0, sl=2005.0, lot=0.5, tp1=2010.0,
                                   tp1_done=True, be_done=False)
    r.case("BUY: BE skipped when entry would loosen the stop",
           condition=(plan_management(buy_be_above, MarketCtx(price=2012.0), **CFG) == []))

    # ── zero-fraction: no partial, but BE still applies at TP1 ───────────────
    r.case("BUY: tp1_close_fraction=0 -> no partial, BE still applies",
           condition=(_kinds(plan_management(
               buy, MarketCtx(price=2010.0),
               tp1_close_fraction=0.0, move_to_be=True, be_offset=0.0,
               trail_enabled=True, trail_atr_mult=0.5)) == [MOVE_SL]))

    # ── Rule 3: swing-trailing (monotonic, never wrong side of price) ───────
    buy_runner = ManagedPosition(direction="BUY", entry=2000.0, sl=2000.0, lot=0.5, tp1=2010.0,
                                 tp1_done=True, be_done=True)
    plan = plan_management(buy_runner, MarketCtx(price=2030.0, atr=5.0, last_swing_low=2020.0), **CFG)
    r.case("BUY: trail to swing_low - 0.5*ATR (2017.5)",
           condition=(_kinds(plan) == [TRAIL_SL] and plan[0].price == 2017.5))
    r.case("BUY: trail is monotonic - a lower swing does not loosen",
           condition=(plan_management(buy_runner,
                      MarketCtx(price=2030.0, atr=5.0, last_swing_low=2001.0), **CFG) == []))
    r.case("BUY: trail never set above the current price",
           condition=(plan_management(buy_runner,
                      MarketCtx(price=2030.0, atr=5.0, last_swing_low=2040.0), **CFG) == []))

    sell_runner = ManagedPosition(direction="SELL", entry=2000.0, sl=2000.0, lot=0.5, tp1=1990.0,
                                  tp1_done=True, be_done=True)
    plan = plan_management(sell_runner, MarketCtx(price=1970.0, atr=5.0, last_swing_high=1980.0), **CFG)
    r.case("SELL: trail to swing_high + 0.5*ATR (1982.5)",
           condition=(_kinds(plan) == [TRAIL_SL] and plan[0].price == 1982.5))

    # ── Flags: BE disabled still trails; trail disabled silences it ─────────
    buy_no_be = ManagedPosition(direction="BUY", entry=2000.0, sl=1990.0, lot=0.5, tp1=2010.0,
                                tp1_done=True, be_done=False)
    r.case("BUY: move_to_be=False -> trailing active without the BE step",
           condition=(_kinds(plan_management(
               buy_no_be, MarketCtx(price=2030.0, atr=5.0, last_swing_low=2020.0),
               tp1_close_fraction=0.5, move_to_be=False, be_offset=0.0,
               trail_enabled=True, trail_atr_mult=0.5)) == [TRAIL_SL]))
    r.case("BUY: trail_enabled=False -> no TRAIL_SL",
           condition=(plan_management(
               buy_runner, MarketCtx(price=2030.0, atr=5.0, last_swing_low=2020.0),
               tp1_close_fraction=0.5, move_to_be=True, be_offset=0.0,
               trail_enabled=False, trail_atr_mult=0.5) == []))

    # ── be_offset shifts break-even off the raw entry ───────────────────────
    plan = plan_management(buy, MarketCtx(price=2010.0),
                           tp1_close_fraction=0.5, move_to_be=True, be_offset=0.5,
                           trail_enabled=True, trail_atr_mult=0.5)
    r.case("BUY: be_offset=0.5 -> BE at entry+0.5 (2000.5)",
           condition=(plan[1].kind == MOVE_SL and plan[1].price == 2000.5))

    # ── Pyramiding guard (classify_entry) ───────────────────────────────────
    v = classify_entry(0, max_concurrent_positions=3, pyramid_add_risk_factor=0.5)
    r.case("classify: 0 open -> first position, full risk",
           condition=(v.allowed and not v.is_add and v.risk_factor == 1.0))
    v = classify_entry(1, max_concurrent_positions=3, pyramid_add_risk_factor=0.5)
    r.case("classify: 1 open -> add at half risk",
           condition=(v.allowed and v.is_add and v.risk_factor == 0.5))
    v = classify_entry(2, max_concurrent_positions=3, pyramid_add_risk_factor=0.5)
    r.case("classify: 2 open -> still an add at half risk",
           condition=(v.allowed and v.is_add and v.risk_factor == 0.5))
    v = classify_entry(3, max_concurrent_positions=3, pyramid_add_risk_factor=0.5)
    r.case("classify: 3 open (cap) -> blocked",
           condition=(not v.allowed and v.risk_factor == 0.0))
    v = classify_entry(1, max_concurrent_positions=1, pyramid_add_risk_factor=0.5)
    r.case("classify: cap=1 -> a 2nd entry is blocked (no pyramiding)",
           condition=(not v.allowed))

    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
