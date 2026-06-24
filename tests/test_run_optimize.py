"""Tests for the optimizer's pure scoring/constraint/objective logic (no Optuna, no IO).

Drives regime_efficiencies / fold_constraints / fold_score / study_objective_value on
synthetic regime-tagged trade lists + fold results — the anti-mirage gate logic — so it's
verifiable without running a study or a backtest.
"""
from __future__ import annotations

import os
import statistics
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "tools"))

from tests._helpers import TestRunner
import run_optimize as opt


def _t(profit, regime):
    return {"profit": profit, "regime": regime}


def main() -> int:
    r = TestRunner("run_optimize")

    # ── regime_efficiencies + worst-regime minimax ──────────────────────────
    trades = [_t(20, "NORMAL"), _t(10, "NORMAL"), _t(-30, "EXTREME"), _t(10, "EXTREME")]
    effs = opt.regime_efficiencies(trades)
    r.case("NORMAL efficiency (rising, no DD)", got=effs["NORMAL"], expected=30.0, abs_tol=0.01)
    r.case("EXTREME efficiency (losing -> negative)", condition=effs["EXTREME"] < 0)
    r.case("fold_score = WORST regime (minimax)", got=opt.fold_score(trades),
           expected=effs["EXTREME"], abs_tol=0.001)

    # ── hard constraints (each breach -> reject with a reason) ───────────────
    twelve = [_t(5, "NORMAL")] * 12
    ok, why = opt.fold_constraints({"max_drawdown_pct": 40.0, "total": 12, "max_consecutive_losses": 1}, twelve)
    r.case("MaxDD > 35% KPI -> reject", condition=(not ok) and "MaxDD" in why)
    ok, why = opt.fold_constraints({"max_drawdown_pct": 5.0, "total": 4, "max_consecutive_losses": 1}, twelve[:4])
    r.case("too few trades -> reject", condition=(not ok) and "trades" in why)
    ok, why = opt.fold_constraints({"max_drawdown_pct": 5.0, "total": 12, "max_consecutive_losses": 4}, twelve)
    r.case("consec-loss cap -> reject", condition=(not ok) and "consec" in why)
    losing = [_t(10, "NORMAL")] * 6 + [_t(-30, "EXTREME"), _t(-30, "EXTREME"),
                                       _t(5, "EXTREME"), _t(5, "EXTREME"), _t(5, "EXTREME")]
    ok, why = opt.fold_constraints({"max_drawdown_pct": 10.0, "total": 11, "max_consecutive_losses": 2}, losing)
    r.case("losing regime (PF<1, n>=5) -> reject", condition=(not ok) and "regime" in why)
    clean = [_t(10, "NORMAL")] * 6 + [_t(8, "HIGH")] * 6
    ok, why = opt.fold_constraints({"max_drawdown_pct": 8.0, "total": 12, "max_consecutive_losses": 2}, clean)
    r.case("clean fold -> ok", condition=ok)

    # ── study objective: reject-propagation + consistency reward ─────────────
    r.case("any fold rejected -> REJECT sentinel",
           got=opt.study_objective_value([{"ok": True, "fold_score": 2.0}, {"ok": False, "fold_score": None}]),
           expected=opt.REJECT)
    fr_vol = [{"ok": True, "fold_score": 2.0}, {"ok": True, "fold_score": 4.0}]
    expect = round(statistics.mean([2, 4]) - opt.FOLD_VAR_LAMBDA * statistics.pstdev([2, 4]), 4)
    r.case("all-ok -> mean - λ·stdev", got=opt.study_objective_value(fr_vol), expected=expect, abs_tol=0.001)
    fr_consistent = [{"ok": True, "fold_score": 3.0}, {"ok": True, "fold_score": 3.0}]
    r.case("consistent folds outscore volatile folds (same mean)",
           condition=opt.study_objective_value(fr_consistent) > opt.study_objective_value(fr_vol))

    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
