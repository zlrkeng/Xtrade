"""Tests for asymmetric drawdown-adjusted sizing.

After the sizing.py signature was unified with the dashboard (registry-driven —
default ``contract_size=100.0`` standard-gold, with ``usd_factor``), the GOLDm#
sizing cases pass the broker-verified spec explicitly (``contract_size=1.0,
min_lot=0.1``) so the expected lot sizes remain the broker-correct values.
"""
from __future__ import annotations

import sys

from tests._helpers import TestRunner
from xtrade.risk.sizing import (
    asymmetric_lot_size, count_consecutive_losses, lot_size_calc,
)

# Broker-verified GOLDm# spec (xtrade.symbols.contract_size/min_lot("GOLDm#")).
_GOLD = dict(contract_size=1.0, min_lot=0.1)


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

    # ── lot_size_calc: broker-verified GOLDm# 1.0/0.1 convention ────────
    # contract_size 1.0 → lot = risk_usd / sl_dist. $1000 @1%, $10 SL → 1.0 lot.
    r.case("lot_size_calc: $1000 @1%, $10 SL → 1.0 lot (contract 1.0)",
           got=lot_size_calc(2000.0, 1990.0, account_balance=1000.0, risk_percent=1.0, **_GOLD),
           expected=1.0)
    # $100 @1%, $10 SL wants exactly 0.1 lot — the broker minimum.
    r.case("lot_size_calc: $100 @1%, $10 SL → 0.1 lot (broker min)",
           got=lot_size_calc(2000.0, 1990.0, account_balance=100.0, risk_percent=1.0, **_GOLD),
           expected=0.1)
    # Sub-floor: $50 @1%, $10 SL wants 0.05 lot → clamped UP to the 0.1 min.
    r.case("lot_size_calc: sub-floor clamps up to 0.1 min_lot",
           got=lot_size_calc(2000.0, 1990.0, account_balance=50.0, risk_percent=1.0, **_GOLD),
           expected=0.1)

    # ── asymmetric_lot_size ─────────────────────────────────────────────
    base = lot_size_calc(2000.0, 1990.0, account_balance=10_000.0, risk_percent=1.0, **_GOLD)
    lot, info = asymmetric_lot_size(2000.0, 1990.0,
                                      account_balance=10_000.0, risk_percent=1.0,
                                      closed_trades=[], **_GOLD)
    r.case("0-loss streak → full size",
           condition=(abs(lot - base) < 1e-6 and not info["reduced"]))

    lot, info = asymmetric_lot_size(2000.0, 1990.0,
                                      account_balance=10_000.0, risk_percent=1.0,
                                      closed_trades=[{"profit": -10}], **_GOLD)
    r.case("1-loss streak → still full (threshold=2)",
           condition=(abs(lot - base) < 1e-6 and not info["reduced"]))

    lot, info = asymmetric_lot_size(2000.0, 1990.0,
                                      account_balance=10_000.0, risk_percent=1.0,
                                      closed_trades=[{"profit": -10}, {"profit": -10}], **_GOLD)
    r.case("2-loss streak → cut to 0.5x",
           condition=(abs(lot - round(base * 0.5, 2)) < 0.01
                       and info["reduced"] and info["scale"] == 0.5))

    lot, info = asymmetric_lot_size(2000.0, 1990.0,
                                      account_balance=10_000.0, risk_percent=1.0,
                                      closed_trades=[{"profit": -10}] * 3, **_GOLD)
    r.case("3-loss streak → 0.25x (floor)",
           condition=(abs(lot - round(base * 0.25, 2)) < 0.01
                       and info["scale"] == 0.25))

    lot, info = asymmetric_lot_size(2000.0, 1990.0,
                                      account_balance=10_000.0, risk_percent=1.0,
                                      closed_trades=[{"profit": -10}] * 8, **_GOLD)
    r.case("8-loss streak → clamped at floor 0.25x",
           condition=(info["scale"] == 0.25))

    lot, info = asymmetric_lot_size(
        2000.0, 1990.0, account_balance=10_000.0, risk_percent=1.0,
        closed_trades=[{"profit": -10}, {"profit": -10}, {"profit": +50}], **_GOLD,
    )
    r.case("recent win restores full size",
           condition=(abs(lot - base) < 1e-6 and not info["reduced"]))

    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
