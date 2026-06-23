"""Tests for the Post-Trade Analyst advisory layer — read-only, deterministic.

Exercises the recommendation rules on synthetic trade logs (no IO, no market
fetch: ``current_regime`` is injected, ``account_balance`` is pinned). Asserts
the advisory invariant that it NEVER recommends raising risk.
"""
from __future__ import annotations

import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "tools"))

from datetime import datetime

from xtrade.config import Settings
from tests._helpers import TestRunner

import post_trade_analyst as pta

S = Settings(account_balance=1000.0)   # pinned balance -> deterministic DD fractions


def _t(profit, regime=None, ts_close="2020-01-01T00:00:00"):
    rec = {"profit": profit, "ts_close": ts_close,
           "result": "WIN" if profit > 0 else "LOSS" if profit < 0 else "BE"}
    if regime:
        rec["regime"] = regime
    return rec


def main() -> int:
    r = TestRunner("post_trade_analyst")

    # Healthy book: net positive, shallow DD, no streak -> OK / x1.0
    healthy = [_t(50), _t(-20), _t(40), _t(30), _t(-10), _t(60)]
    rep = pta.analyze_trade_log(healthy, settings=S, current_regime="NORMAL")
    r.case("healthy -> OK", got=rep["recommendation"]["severity"], expected="OK")
    r.case("healthy -> x1.0", got=rep["recommendation"]["risk_multiplier"], expected=1.0)
    r.case("net pnl correct", got=rep["equity"]["net_pnl"], expected=150.0)

    # 3 consecutive losses -> DE-RISK x0.5 (front-runs the 4-loss hard cap)
    streak3 = [_t(100), _t(-30), _t(-30), _t(-30)]
    rep = pta.analyze_trade_log(streak3, settings=S, current_regime="NORMAL")
    r.case("3-loss streak -> DE-RISK", got=rep["recommendation"]["severity"], expected="DE-RISK")
    r.case("3-loss streak -> x0.5", got=rep["recommendation"]["risk_multiplier"], expected=0.5)
    r.case("streak counted = 3", got=rep["consecutive_losses"], expected=3)

    # 4 consecutive losses -> PAUSE (hard cap reached)
    streak4 = [_t(100), _t(-30), _t(-30), _t(-30), _t(-30)]
    rep = pta.analyze_trade_log(streak4, settings=S, current_regime="NORMAL")
    r.case("4-loss streak -> PAUSE", got=rep["recommendation"]["severity"], expected="PAUSE")

    # Deep drawdown (>= 25%) -> PAUSE; start 1000, -280 -> 28% from peak
    rep = pta.analyze_trade_log([_t(-280)], settings=S, current_regime="NORMAL")
    r.case("28% DD -> PAUSE", got=rep["recommendation"]["severity"], expected="PAUSE")
    r.case("current_dd_frac ~0.28", got=rep["equity"]["current_dd_frac"], expected=0.28, abs_tol=0.001)

    # Moderate drawdown (>= 16.5%, < 25%) -> DE-RISK; -180 -> 18%
    rep = pta.analyze_trade_log([_t(-180)], settings=S, current_regime="NORMAL")
    r.case("18% DD -> DE-RISK", got=rep["recommendation"]["severity"], expected="DE-RISK")

    # EXTREME regime overlay -> DE-RISK even on an otherwise-healthy book
    rep = pta.analyze_trade_log(healthy, settings=S, current_regime="EXTREME")
    r.case("EXTREME regime -> DE-RISK", got=rep["recommendation"]["severity"], expected="DE-RISK")

    # Per-regime PF rule: HIGH-regime PF < 1.0 over >= 8 trades -> DE-RISK
    # Interleaved so there's no trailing loss-streak masking the regime rule.
    hi = []
    for _ in range(4):
        hi += [_t(-30, "HIGH"), _t(10, "HIGH")]      # gw 40 / gl 120 -> PF 0.33, n=8, ends on a win
    rep = pta.analyze_trade_log(hi, settings=S, current_regime="HIGH")
    r.case("HIGH-regime PF<1 (n>=8) -> DE-RISK", got=rep["recommendation"]["severity"], expected="DE-RISK")
    r.case("regime bucket PF computed",
           condition=rep["regime_buckets"]["HIGH"]["pf"] < 1.0 and rep["regime_buckets"]["HIGH"]["n"] == 8)

    # today_pnl picks up ONLY today's closes
    today = datetime.now().date().isoformat()
    rep = pta.analyze_trade_log([_t(-50, ts_close="2020-01-01T00:00:00"),
                                 _t(-40, ts_close=today + "T10:00:00")],
                                settings=S, current_regime="NORMAL")
    r.case("today PnL = only today's closes", got=rep["today_pnl"], expected=-40.0)

    # PARTIAL_TP bookings are not standalone closed trades
    rep = pta.analyze_trade_log([_t(50), {"profit": 25, "event": "PARTIAL_TP",
                                          "ts_close": "2020-01-01T00:00:00"}],
                                settings=S, current_regime="NORMAL")
    r.case("PARTIAL_TP excluded from closed count", got=rep["closed_trades"], expected=1)

    # Empty log -> graceful OK (no trades, nothing to flag)
    rep = pta.analyze_trade_log([], settings=S, current_regime="NORMAL")
    r.case("empty log -> OK / x1.0",
           condition=rep["closed_trades"] == 0 and rep["recommendation"]["risk_multiplier"] == 1.0)

    # ADVISORY INVARIANT: never recommends raising risk, in any scenario
    raised = False
    for scen in (healthy, streak3, streak4, [_t(-280)], [_t(-180)], hi):
        rr = pta.analyze_trade_log(scen, settings=S, current_regime="EXTREME")["recommendation"]
        if rr["recommended_risk_percent"] > S.risk_percent:
            raised = True
            break
    r.case("NEVER recommends raising risk (lower-only)", condition=not raised)

    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
