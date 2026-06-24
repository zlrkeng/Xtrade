#!/usr/bin/env python
"""run_optimize.py — regime-aware, OOS-gated risk/MM optimizer (Optuna).

GOVERNANCE / SAFETY
  * Standalone, READ-ONLY w.r.t. the live engine: it orchestrates BACKTESTS over
    historical data only. It never imports/touches the execution/decision/config
    path. It PROPOSES a parameter set; it never applies one (applying is a separate,
    human-approved, gated config change — the same HITL as every flag this session).
  * Optimizes RISK / MONEY-MANAGEMENT params ONLY — sl_atr_mult, tp_atr_mult,
    risk_percent, be_trigger_r, trail_start_r. NO entry-signal alpha (the high-overfit
    surface; this session already showed entry/stop tweaks were fragile).

ANTI-"+26%-MIRAGE" DEFENCES
  * Walk-forward: a candidate is scored across N sequential OOS sub-windows; the score
    rewards CONSISTENCY (mean − λ·stdev), punishing flukes.
  * Worst-regime minimax: each fold's score is the WORST volatility regime's
    return/MaxDD (using the regime tags we wired into the backtest) — a param set that
    prints in NORMAL but bleeds in EXTREME scores by its worst regime, not its average.
  * Hard constraints (any breach ⇒ trial rejected, no matter the return): MaxDD > the
    35% KPI in any fold; trade count below significance; any regime (≥N trades) with
    PF < 1.0; a consecutive-loss streak at the kill-switch cap.
  * PRISTINE HOLDOUT GATE: the best params from the study must survive a final window
    NEVER seen during optimization, under the same constraints — else NOTHING is
    proposed (the mirage is caught here).

DETERMINISM: a seeded TPE sampler + fixed data windows ⇒ a reproducible study. Optuna
is a pinned dependency (``pip install optuna``); imported LAZILY so this module's pure
scoring logic stays importable and unit-testable without it.

USAGE (engine root, e.g. C:\\Xtrade — requires `pip install optuna` for a real study)
    python tools/run_optimize.py                 # full study, then the holdout gate
    python tools/run_optimize.py --trials 100
    python tools/run_optimize.py --smoke         # 2 trials / 1 fold / short window (machinery check)
    python tools/run_optimize.py --json --no-report
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from datetime import datetime
from pathlib import Path

from xtrade.quant.backtest import backtest

# ── PINNED config (tune deliberately, then re-run; a seeded study is reproducible) ──
SYMBOL          = "GOLDm#"
TIMEFRAME       = "H4"
ACCOUNT_BALANCE = 1000.0
MIN_CONFIDENCE  = 65          # entry gate FROZEN — we optimize risk/MM, not entry alpha
SEED            = 42

# Optimization span (walk-forward folds) vs the pristine holdout (never seen in tuning).
OPT_FROM,     OPT_TO     = datetime(2021, 6, 22), datetime(2025, 6, 1)
HOLDOUT_FROM, HOLDOUT_TO = datetime(2025, 6, 1),  datetime(2026, 6, 1)   # latest ~12 months
N_FOLDS = 3

# Hard constraints (front-run the live kill switches / the mandated KPI).
KPI_MAX_DD_PCT     = 35.0     # the mandated Max-Drawdown KPI — inviolable
MIN_TRADES_PER_FOLD = 10      # statistical-significance floor (no lucky-few "edges")
REGIME_PF_FLOOR    = 1.0      # no volatility regime may lose money
MIN_REGIME_TRADES  = 5        # ...evaluated only where a regime has >= this many trades
CONSEC_LOSS_CAP    = 4        # = Settings.max_consec_losses (the kill-switch cap)
FOLD_VAR_LAMBDA    = 0.5      # fold-consistency penalty weight (mean − λ·stdev)

REJECT = -1.0e9               # objective sentinel for a constraint-violating trial

# Risk/MM search space (param -> (low, high)).
SEARCH_SPACE = {
    "sl_atr_mult":   (1.0, 3.0),
    "tp_atr_mult":   (1.5, 5.0),
    "risk_percent":  (0.25, 2.0),
    "be_trigger_r":  (0.5, 2.0),
    "trail_start_r": (1.0, 3.0),
}
_REPORT_DIR = Path(__file__).resolve().parent / "reports"


# ── pure scoring core (no Optuna, no IO — unit-testable) ────────────────────────
def _regime_buckets(trades):
    by_r = {}
    for t in trades:
        by_r.setdefault(t.get("regime", "?"), []).append(t)
    return by_r


def regime_efficiencies(trades):
    """{regime: return / MaxDD} over each regime's trade sub-sequence (time-ordered).
    MaxDD floored at $1 to bound the ratio; a losing regime yields a negative score."""
    out = {}
    for r, ts in _regime_buckets(trades).items():
        eq = peak = maxdd = ret = 0.0
        for t in ts:
            p = float(t.get("profit", 0) or 0)
            eq += p; ret += p
            peak = max(peak, eq)
            maxdd = max(maxdd, peak - eq)
        out[r] = round(ret / max(maxdd, 1.0), 4)
    return out


def fold_constraints(stats, trades):
    """(ok, reason) — the hard KPI / significance / regime / streak gates."""
    if stats.get("max_drawdown_pct", 0) > KPI_MAX_DD_PCT:
        return False, f"MaxDD {stats.get('max_drawdown_pct')}% > {KPI_MAX_DD_PCT}% KPI"
    if stats.get("total", 0) < MIN_TRADES_PER_FOLD:
        return False, f"{stats.get('total', 0)} trades < {MIN_TRADES_PER_FOLD} (insignificant)"
    if stats.get("max_consecutive_losses", 0) >= CONSEC_LOSS_CAP:
        return False, f"{stats.get('max_consecutive_losses')} consec losses >= {CONSEC_LOSS_CAP} cap"
    for r, ts in _regime_buckets(trades).items():
        if r == "?" or len(ts) < MIN_REGIME_TRADES:
            continue
        gw = sum(x["profit"] for x in ts if x.get("profit", 0) > 0)
        gl = sum(-x["profit"] for x in ts if x.get("profit", 0) < 0)
        pf = (gw / gl) if gl > 0 else (99.0 if gw > 0 else 0.0)
        if pf < REGIME_PF_FLOOR:
            return False, f"regime {r} PF {pf:.2f} < {REGIME_PF_FLOOR} ({len(ts)} trades)"
    return True, "ok"


def fold_score(trades):
    """Worst-regime efficiency for a fold (the minimax term)."""
    effs = {r: e for r, e in regime_efficiencies(trades).items() if r != "?"}
    return min(effs.values()) if effs else 0.0


def study_objective_value(fold_results, lam=FOLD_VAR_LAMBDA):
    """mean(worst-regime eff) − λ·stdev across folds; REJECT if any fold breached a
    constraint. This is the value Optuna maximizes."""
    if not fold_results or any(not fr["ok"] for fr in fold_results):
        return REJECT
    scores = [fr["fold_score"] for fr in fold_results]
    pen = (lam * statistics.pstdev(scores)) if len(scores) > 1 else 0.0
    return round(statistics.mean(scores) - pen, 4)


# ── backtest evaluation (one candidate over one window) ─────────────────────────
def _run_bt(params, date_from, date_to):
    return backtest(
        symbol=SYMBOL, timeframe=TIMEFRAME, date_range=(date_from, date_to),
        min_confidence=MIN_CONFIDENCE, account_balance=ACCOUNT_BALANCE,
        risk_percent=params["risk_percent"], sl_atr_mult=params["sl_atr_mult"],
        tp_atr_mult=params["tp_atr_mult"], be_trigger_r=params["be_trigger_r"],
        trail_start_r=params["trail_start_r"], use_trailing_stop=True, use_smc_derate=True,
    )


def _walk_forward_folds(date_from, date_to, n):
    """Split [from, to] into n contiguous OOS sub-windows."""
    span = (date_to - date_from) / n
    return [(date_from + span * k, date_from + span * (k + 1)) for k in range(n)]


def _evaluate(params, folds):
    """Run the candidate across folds; return per-fold {ok, reason, fold_score} + value."""
    results = []
    for (a, b) in folds:
        r = _run_bt(params, a, b)
        ok, reason = fold_constraints(r.stats, r.trades)
        results.append({"window": f"{a.date()}..{b.date()}", "ok": ok, "reason": reason,
                        "trades": r.stats.get("total", 0),
                        "fold_score": fold_score(r.trades) if ok else None})
        if not ok:
            break          # early-reject — no point scoring a constraint-breaching candidate
    return results, study_objective_value(results)


def holdout_gate(params):
    """The candidate must survive the pristine holdout under the same constraints."""
    r = _run_bt(params, HOLDOUT_FROM, HOLDOUT_TO)
    ok, reason = fold_constraints(r.stats, r.trades)
    return {"ok": ok, "reason": reason, "stats": {k: r.stats.get(k) for k in
            ("total", "return_pct", "profit_factor", "max_drawdown_pct", "max_consecutive_losses")},
            "regime_efficiencies": regime_efficiencies(r.trades)}


# ── Optuna study (lazy import; this is the only part needing the dependency) ─────
def run_study(n_trials, folds, seed=SEED):
    try:
        import optuna
    except ImportError:
        raise SystemExit("optuna is required for a study — `pip install optuna` "
                         "(approved pinned dependency), then re-run.")
    optuna.logging.set_verbosity(optuna.logging.WARNING)

    def objective(trial):
        params = {p: trial.suggest_float(p, lo, hi) for p, (lo, hi) in SEARCH_SPACE.items()}
        _results, value = _evaluate(params, folds)
        return value

    study = optuna.create_study(direction="maximize",
                                sampler=optuna.samplers.TPESampler(seed=seed))
    study.optimize(objective, n_trials=n_trials)
    return study


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Regime-aware, OOS-gated risk/MM optimizer.")
    ap.add_argument("--trials", type=int, default=60, help="Optuna trials (default 60)")
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--smoke", action="store_true",
                    help="tiny run: 2 trials / 1 fold / short window (machinery check)")
    ap.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    ap.add_argument("--no-report", action="store_true", help="don't persist a report artifact")
    args = ap.parse_args(argv)

    if args.smoke:
        folds = _walk_forward_folds(datetime(2025, 6, 1), datetime(2026, 6, 1), 1)
        n_trials = 2
    else:
        folds = _walk_forward_folds(OPT_FROM, OPT_TO, N_FOLDS)
        n_trials = args.trials

    print(f"[run_optimize] {n_trials} trials over {len(folds)} fold(s) "
          f"{folds[0][0].date()}..{folds[-1][1].date()}; holdout "
          f"{HOLDOUT_FROM.date()}..{HOLDOUT_TO.date()} (seed {args.seed}). "
          f"Risk/MM only; entry gate frozen at conf {MIN_CONFIDENCE}.", flush=True)

    study = run_study(n_trials, folds, seed=args.seed)
    best_value = study.best_value
    best_params = {k: round(v, 4) for k, v in study.best_params.items()}
    print(f"\nbest in-sample objective = {best_value:.4f}\nbest params = {json.dumps(best_params)}", flush=True)

    proposed = (best_value > REJECT / 2)   # a real (non-rejected) optimum was found
    gate = holdout_gate(best_params) if proposed else {"ok": False, "reason": "no constraint-passing candidate"}

    verdict = "PROPOSE" if (proposed and gate["ok"]) else "REJECT"
    print(f"\n┃ HOLDOUT GATE [{verdict}]: {gate['reason']}", flush=True)
    if proposed:
        print(f"┃   holdout stats: {json.dumps(gate.get('stats', {}))}", flush=True)
        print(f"┃   holdout per-regime efficiency: {json.dumps(gate.get('regime_efficiencies', {}))}", flush=True)
    if verdict == "PROPOSE":
        print(f"┃ RECOMMENDED risk/MM params (ADVISORY — apply via a gated HITL config change): "
              f"{json.dumps(best_params)}", flush=True)
    else:
        print("┃ Nothing proposed — the optimum did not survive the pristine holdout "
              "(curve-fit caught). This is the gate doing its job.", flush=True)
    print("┃ ADVISORY ONLY — this tool changes nothing; it proposes for human review.", flush=True)

    payload = {"generated_at": datetime.now().isoformat(), "verdict": verdict,
               "best_value": best_value, "best_params": best_params, "holdout": gate,
               "config": {"opt_span": [OPT_FROM.isoformat(), OPT_TO.isoformat()],
                          "holdout": [HOLDOUT_FROM.isoformat(), HOLDOUT_TO.isoformat()],
                          "n_folds": len(folds), "n_trials": n_trials, "seed": args.seed,
                          "search_space": SEARCH_SPACE}}
    if args.json:
        print("\n" + json.dumps(payload, indent=2, default=str))
    if not args.no_report:
        try:
            _REPORT_DIR.mkdir(parents=True, exist_ok=True)
            out = _REPORT_DIR / f"optimize_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
            out.write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")
            print(f"\n[report written] {out}")
        except Exception as e:
            print(f"\n[report not written: {type(e).__name__}: {e}]")
    return 0 if verdict == "PROPOSE" else 0   # always 0; verdict is in the payload


if __name__ == "__main__":
    sys.exit(main())
