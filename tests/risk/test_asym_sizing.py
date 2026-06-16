"""Tests for asymmetric drawdown-adjusted sizing."""
from __future__ import annotations

import sys

from tests._helpers import TestRunner
from xtrade.risk.sizing import (
    asymmetric_lot_size, count_consecutive_losses, lot_size_calc,
)


def main() -> int:
    r = TestRunner("asym_sizing")

    # ── count_consecutive_losses ────────────────────────────────────────
    trades = [
        {"profit": +50}, {"profit": -20}, {"profit": -30}, {"profit": -10},
    ]
    r.case("3 trailing losses counted",
           got=count_consecutive_losses(trades), expected=3)

    trades = [{"profit": -20}, {"profit": -30}, {"profit": +50}]
    r.case("win breaks the streak",
           got=count_consecutive_losses(trades), expected=0)

    trades = []
    r.case("empty log -> 0 streak",
           got=count_consecutive_losses(trades), expected=0)

    # Strategy filter scopes correctly
    trades = [
        {"profit": -10, "strategy": "A"},
        {"profit": -10, "strategy": "B"},
        {"profit": -10, "strategy": "A"},
    ]
    r.case("strategy_filter counts only that strategy",
           got=count_consecutive_losses(trades, strategy_filter="A"),
           expected=2)

    # ── lot_size_calc: broker-verified 1.0/0.1 convention ───────────────
    # contract_size 1.0 → lot = risk_usd / sl_dist. $1000 @1%, $10 SL → 1.0 lot.
    r.case("lot_size_calc: $1000 @1%, $10 SL → 1.0 lot (contract 1.0)",
           got=lot_size_calc(2000.0, 1990.0, account_balance=1000.0, risk_percent=1.0),
           expected=1.0)
    # $100 @1%, $10 SL wants exactly 0.1 lot — the broker minimum.
    r.case("lot_size_calc: $100 @1%, $10 SL → 0.1 lot (broker min)",
           got=lot_size_calc(2000.0, 1990.0, account_balance=100.0, risk_percent=1.0),
           expected=0.1)
    # Sub-floor: $50 @1%, $10 SL wants 0.05 lot → clamped UP to the 0.1 min.
    r.case("lot_size_calc: sub-floor clamps up to 0.1 min_lot",
           got=lot_size_calc(2000.0, 1990.0, account_balance=50.0, risk_percent=1.0),
           expected=0.1)

    # ── asymmetric_lot_size ─────────────────────────────────────────────
    base = lot_size_calc(2000.0, 1990.0, account_balance=10_000.0, risk_percent=1.0)
    lot, info = asymmetric_lot_size(2000.0, 1990.0,
                                      account_balance=10_000.0, risk_percent=1.0,
                                      closed_trades=[])
    r.case("0-loss streak → full size",
           condition=(abs(lot - base) < 1e-6 and not info["reduced"]))

    lot, info = asymmetric_lot_size(2000.0, 1990.0,
                                      account_balance=10_000.0, risk_percent=1.0,
                                      closed_trades=[{"profit": -10}])
    r.case("1-loss streak → still full (threshold=2)",
           condition=(abs(lot - base) < 1e-6 and not info["reduced"]))

    lot, info = asymmetric_lot_size(2000.0, 1990.0,
                                      account_balance=10_000.0, risk_percent=1.0,
                                      closed_trades=[{"profit": -10}, {"profit": -10}])
    r.case("2-loss streak → cut to 0.5x",
           condition=(abs(lot - round(base * 0.5, 2)) < 0.01
                       and info["reduced"] and info["scale"] == 0.5))

    lot, info = asymmetric_lot_size(2000.0, 1990.0,
                                      account_balance=10_000.0, risk_percent=1.0,
                                      closed_trades=[{"profit": -10}] * 3)
    r.case("3-loss streak → 0.25x (floor)",
           condition=(abs(lot - round(base * 0.25, 2)) < 0.01
                       and info["scale"] == 0.25))

    lot, info = asymmetric_lot_size(2000.0, 1990.0,
                                      account_balance=10_000.0, risk_percent=1.0,
                                      closed_trades=[{"profit": -10}] * 8)
    r.case("8-loss streak → clamped at floor 0.25x",
           condition=(info["scale"] == 0.25))

    lot, info = asymmetric_lot_size(
        2000.0, 1990.0, account_balance=10_000.0, risk_percent=1.0,
        closed_trades=[{"profit": -10}, {"profit": -10}, {"profit": +50}],
    )
    r.case("recent win restores full size",
           condition=(abs(lot - base) < 1e-6 and not info["reduced"]))

    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
