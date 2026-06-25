"""optimize_kama — headless walk-forward Optuna optimizer over the SAME engine.

Objective: maximize the **Calmar ratio** in-sample; report **out-of-sample**
performance only. Reuses the exact backtester the CLI/notebook use — no separate
optimization code path. Example:

    python run_optimize_engine/optimize_kama.py --mode rolling \
        --is-len 378 --oos-len 63 --n-trials 40
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import src.strategies  # noqa: E402,F401  (registers strategies)
from src.data.openbb_adapter import OpenBBAdapter  # noqa: E402
from src.engine.config import BacktestConfig  # noqa: E402
from src.optimize.walkforward import WFConfig, run_walk_forward  # noqa: E402


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Walk-forward Calmar optimizer.")
    p.add_argument("--symbol", default="AAPL")
    p.add_argument("--start", default="2023-01-01")
    p.add_argument("--end", default="2026-04-01")
    p.add_argument("--timeframe", default="D1")
    p.add_argument("--mode", choices=["rolling", "expanding"], default="rolling")
    p.add_argument("--is-len", type=int, default=378)
    p.add_argument("--oos-len", type=int, default=63)
    p.add_argument("--step", type=int, default=None, help="default = oos-len")
    p.add_argument("--n-trials", type=int, default=40)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--fees", type=float, default=0.0)
    p.add_argument("--slippage", type=float, default=0.0)
    args = p.parse_args(argv)

    df = OpenBBAdapter().get_ohlcv(args.symbol, args.start, args.end, args.timeframe)
    if df is None or len(df) == 0:
        print("[optimize] no data"); return 1

    cfg = WFConfig(mode=args.mode, is_len=args.is_len, oos_len=args.oos_len,
                   step=args.step or args.oos_len, n_trials=args.n_trials, seed=args.seed)
    base = BacktestConfig.with_costs(fees=args.fees, slippage=args.slippage)

    print(f"=== Walk-Forward ({cfg.mode}) | {args.symbol} {args.start}..{args.end} "
          f"({len(df)} bars) ===")
    print(f"  IS={cfg.is_len}  OOS={cfg.oos_len}  step={cfg.step}  trials/fold={cfg.n_trials}"
          f"  costs(fees={args.fees},slip={args.slippage})  objective=Calmar\n")

    res = run_walk_forward(df, "kama_bbands_v1", cfg, base)
    print(res.folds.to_string(index=False))

    a = res.aggregate
    print("\n--- AGGREGATE (out-of-sample only) ---")
    print(f"  mean IS Calmar  : {res.folds['IS_calmar'].mean():.3f}")
    print(f"  mean OOS Calmar : {res.folds['OOS_calmar'].mean():.3f}")
    print(f"  Walk-Forward Efficiency (OOS/IS): {res.wfe:.2f}")
    if a:
        print(f"  OOS folds positive : {a['OOS_folds_positive']}/{a['n_folds']}")
        print(f"  STITCHED OOS  -> Calmar {a['OOS_stitched_calmar']:.3f} | "
              f"Sharpe {a['OOS_stitched_sharpe']:.3f} | "
              f"MaxDD {a['OOS_stitched_maxdd%']:.2f}% | "
              f"Return {a['OOS_total_return%']:.2f}%")

    # Honest verdict — driven by the STITCHED OOS curve, not the noisy per-fold
    # mean (which a couple of lucky folds can inflate). ASCII only (Win console).
    wfe = res.wfe
    s_sharpe = a.get("OOS_stitched_sharpe", float("nan"))
    s_calmar = a.get("OOS_stitched_calmar", float("nan"))
    pos_frac = (a.get("OOS_folds_positive", 0) / a.get("n_folds", 1)) if a else 0.0
    robust = (wfe == wfe and wfe >= 0.5 and s_sharpe >= 0.8
              and s_calmar >= 0.8 and pos_frac >= 0.5)
    if robust:
        verdict = "ROBUST -- edge survives OOS (stitched Sharpe/Calmar hold up)"
    else:
        verdict = ("FRAGILE -- OOS degrades vs IS (likely overfit). The per-fold "
                   "mean Calmar/WFE is noise-inflated; trust the STITCHED OOS curve.")
    print(f"\n  VERDICT: {verdict}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
