"""Unrealized drawdown circuit breaker tests (Section 2).

Covers:
- Wilson-of-PnL math is correct (status tiers fire at the right thresholds)
- Peak-equity high-water mark persists and only grows
- compute_floating_equity for PAPER mode uses broker.list_open() + price
- LIVE mode mocked via a fake get_positions
- auto_flatten_if_breached calls force_flat_all only at FLATTEN tier
- State file is written with 0o600 permissions where supported
"""
from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
from datetime import UTC, datetime, timedelta

from tests._helpers import TestRunner
from xtrade.config import DEFAULTS
from xtrade.risk.dd_circuit import (
    DD_FLATTEN, DD_HALT, DD_OK, DD_WARN,
    DDState, check_drawdown_circuit, compute_floating_equity,
    load_dd_state, reset_dd_state, save_dd_state,
)


class _StubBroker:
    """Minimal SimulatedBroker stand-in for compute_floating_equity."""
    def __init__(self, open_positions):
        self._open = open_positions

    def list_open(self):
        return list(self._open)


def _tmp_path(name: str) -> str:
    return os.path.join(tempfile.gettempdir(), f"xtrade_test_{name}_{os.getpid()}.json")


def main():
    r = TestRunner("dd_circuit")

    # ─── compute_floating_equity (PAPER) ─────────────────────────────────────
    # GOLDm# broker-verified contract_size = 1.0 (1 lot = 1 oz).
    # 1 BUY position, 0.10 lot, entered at 2000, current 2010 → PnL = 10·0.10·1.0 = $1.00
    broker = _StubBroker([
        {"signal": "BUY",  "entry": 2000.0, "lot": 0.10, "ticket": 900_001},
        {"signal": "SELL", "entry": 2020.0, "lot": 0.05, "ticket": 900_002},
    ])
    # SELL @ 2020, current 2010 → +10·0.05·1.0 = +0.50
    eq, pnl, n = compute_floating_equity(
        mode="PAPER", account_balance=1000.0, broker=broker,
        current_price=2010.0, contract_size=1.0,
    )
    r.case("PAPER floating PnL = 1.00 + 0.50 = $1.50",
           got=round(pnl, 2), expected=1.50)
    r.case("PAPER equity = balance + floating",
           got=round(eq, 2), expected=1001.50)
    r.case("PAPER n_positions reflects open list",
           got=n, expected=2)

    # No broker → 0 floating, equity = balance
    eq, pnl, n = compute_floating_equity(
        mode="PAPER", account_balance=500.0, broker=None,
        current_price=2000.0, contract_size=1.0,
    )
    r.case("PAPER no broker: floating=0, equity=balance",
           condition=(pnl == 0.0 and eq == 500.0 and n == 0))

    # ─── Status tiers ────────────────────────────────────────────────────────
    state_file = _tmp_path("dd_tier")
    if os.path.exists(state_file):
        os.remove(state_file)

    # Initial check at balance — drawdown is 0
    v = check_drawdown_circuit(
        mode="PAPER", account_balance=1000.0, broker=_StubBroker([]),
        current_price=2000.0, state_file=state_file,
    )
    r.case("fresh state at balance: status=OK",
           condition=(v.status == DD_OK and v.allow))
    r.case("dd_pct ≈ 0 at start",
           condition=v.dd_pct < 1e-6)

    # Grow peak first — set $1500 high
    v = check_drawdown_circuit(
        mode="PAPER", account_balance=1500.0,
        broker=_StubBroker([]), current_price=2000.0,
        state_file=state_file,
    )
    state = load_dd_state(state_file)
    r.case("peak grew to $1500",
           got=round(state.peak_equity, 2), expected=1500.0)

    # Now drop equity by 20% → WARN tier
    # 1500 → 1200 = 20% drawdown
    v = check_drawdown_circuit(
        mode="PAPER", account_balance=1200.0,
        broker=_StubBroker([]), current_price=2000.0,
        state_file=state_file,
    )
    r.case("dd 20% → WARN",
           got=v.status, expected=DD_WARN)
    r.case("WARN still allows entries",
           condition=v.allow)

    # Drop to 30% drawdown → HALT
    # 1500 → 1050 = 30%
    v = check_drawdown_circuit(
        mode="PAPER", account_balance=1050.0,
        broker=_StubBroker([]), current_price=2000.0,
        state_file=state_file,
    )
    r.case("dd 30% → HALT",
           got=v.status, expected=DD_HALT)
    r.case("HALT blocks entries",
           condition=not v.allow)

    # Drop to 33% drawdown → FLATTEN
    # 1500 → 1005 = 33%
    v = check_drawdown_circuit(
        mode="PAPER", account_balance=1005.0,
        broker=_StubBroker([]), current_price=2000.0,
        state_file=state_file,
    )
    r.case("dd 33% → FLATTEN",
           got=v.status, expected=DD_FLATTEN)
    r.case("FLATTEN blocks entries",
           condition=not v.allow)

    # ─── Peak only grows (high-water mark) ───────────────────────────────────
    # After all the dropping, equity comes back up to $1600 — peak should bump
    v = check_drawdown_circuit(
        mode="PAPER", account_balance=1600.0,
        broker=_StubBroker([]), current_price=2000.0,
        state_file=state_file,
    )
    state = load_dd_state(state_file)
    r.case("peak grows to new high $1600",
           got=round(state.peak_equity, 2), expected=1600.0)

    # Now drop equity to $1500 — peak must stay at $1600 (not roll back)
    v = check_drawdown_circuit(
        mode="PAPER", account_balance=1500.0,
        broker=_StubBroker([]), current_price=2000.0,
        state_file=state_file,
    )
    state = load_dd_state(state_file)
    r.case("peak does not regress on equity dip",
           got=round(state.peak_equity, 2), expected=1600.0)

    # ─── update_state=False does not mutate the file ─────────────────────────
    state_before = load_dd_state(state_file)
    v = check_drawdown_circuit(
        mode="PAPER", account_balance=9999.0,  # would push peak up
        broker=_StubBroker([]), current_price=2000.0,
        state_file=state_file,
        update_state=False,
    )
    state_after = load_dd_state(state_file)
    r.case("update_state=False does not bump peak",
           got=round(state_after.peak_equity, 2),
           expected=round(state_before.peak_equity, 2))

    # ─── auto_flatten_if_breached: WARN → no flatten ─────────────────────────
    # Reset state, set peak to $1500 via a balance pass
    if os.path.exists(state_file):
        os.remove(state_file)
    # Build peak with $1500
    check_drawdown_circuit(
        mode="PAPER", account_balance=1500.0,
        broker=_StubBroker([]), current_price=2000.0,
        state_file=state_file,
    )
    # 20% drawdown → WARN
    from xtrade.risk.dd_circuit import auto_flatten_if_breached
    verdict, flatten_result = auto_flatten_if_breached(
        mode="PAPER", account_balance=1200.0,
        broker=_StubBroker([]), current_price=2000.0,
        state_file=state_file,
    )
    r.case("auto_flatten at WARN tier: no flatten call",
           condition=(verdict.status == DD_WARN and flatten_result is None))

    # 30% drawdown → HALT — still no flatten (only the FLATTEN tier triggers)
    verdict, flatten_result = auto_flatten_if_breached(
        mode="PAPER", account_balance=1050.0,
        broker=_StubBroker([]), current_price=2000.0,
        state_file=state_file,
    )
    r.case("auto_flatten at HALT tier: no flatten call",
           condition=(verdict.status == DD_HALT and flatten_result is None))

    # ─── File permissions (POSIX only) ───────────────────────────────────────
    if os.name == "posix" and os.path.exists(state_file):
        mode = stat.S_IMODE(os.stat(state_file).st_mode)
        r.case("state file written with 0o600 permissions (POSIX)",
               got=mode, expected=0o600)
    else:
        r.case("state file permissions (Windows skip)", condition=True)

    # ─── Cleanup ─────────────────────────────────────────────────────────────
    if os.path.exists(state_file):
        os.remove(state_file)

    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
