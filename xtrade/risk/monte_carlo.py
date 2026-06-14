"""Risk team — Stage 7+ gap fill.

Bootstrap Monte Carlo over a per-trade PnL series. The typical pipeline is:

    from xtrade.quant.backtest import backtest
    from xtrade.risk.monte_carlo import bootstrap_simulation

    result = backtest(symbol="GOLDm#", bars=1000)
    pnls = [t["profit"] for t in result.trades]
    mc = bootstrap_simulation(pnls, n_trades=len(pnls), n_simulations=10_000)
    print(mc["p5_final_pnl"], mc["p95_max_dd"])

What it does:
  1. Resamples the input PnL series with replacement to construct N
     synthetic equity curves of length `n_trades`.
  2. For each curve, computes the final cumulative PnL and the max
     peak-to-trough drawdown.
  3. Returns distribution stats: mean / median / std / percentiles of
     final PnL and max DD, plus the probability of finishing profitable
     and the probability of breaching a `ruin_threshold`.

Limitations:
  - Bootstrap assumes trades are i.i.d. In reality strategies have
    auto-correlation, regime dependence, and trade-clustering. Use
    block-bootstrap (TODO) for more realism when those matter.
  - Crash-replay against named historical windows (2008, 2020-03,
    2022-LDI) is not implemented in this module. Run the backtester
    over a specific date range instead once mt5_client gains
    `get_ohlcv_range()` — flagged in MIGRATION_PLAN.md follow-ups.

CLI:
    python -m xtrade.risk.monte_carlo --bars 1000 --n-sims 10000
    python -m xtrade.risk.monte_carlo --bars 500 --ruin 5000 --seed 7
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from typing import Optional, Sequence

import numpy as np

from xtrade.risk.var import historical_cvar, historical_var


@dataclass
class MCResult:
    """Summary of a bootstrap simulation. Aggregates over n_simulations curves."""
    n_simulations: int
    n_trades_per_sim: int
    mean_final_pnl: float
    median_final_pnl: float
    std_final_pnl: float
    p5_final_pnl: float
    p25_final_pnl: float
    p75_final_pnl: float
    p95_final_pnl: float
    mean_max_dd: float
    p50_max_dd: float
    p95_max_dd: float
    p99_max_dd: float
    pct_profitable: float
    pct_ruined: float
    var_95: float
    cvar_95: float
    seed: int


def bootstrap_simulation(returns: Sequence[float],
                          n_trades: Optional[int] = None,
                          n_simulations: int = 10_000,
                          ruin_threshold: Optional[float] = None,
                          seed: int = 42) -> dict:
    """Run `n_simulations` bootstrap resamples of `n_trades` PnLs.

    Returns a dict (also constructable as MCResult). All money amounts
    inherit the unit of `returns` (typically USD).

    `ruin_threshold` is a positive number; pct_ruined counts simulations
    whose minimum equity dipped at-or-below `-ruin_threshold`. Defaults
    to None (pct_ruined is 0.0).
    """
    arr = np.asarray(list(returns) if returns else [], dtype=float)
    if arr.size < 2:
        return _empty_result(n_simulations, n_trades or 0, seed)

    n_trades = int(n_trades or arr.size)
    if n_trades < 1:
        return _empty_result(n_simulations, n_trades, seed)

    rng = np.random.default_rng(seed)
    # Sample (n_simulations, n_trades) with replacement
    sims = rng.choice(arr, size=(n_simulations, n_trades), replace=True)
    # Cumulative equity per simulation
    equity = np.cumsum(sims, axis=1)
    final_pnl = equity[:, -1]

    # Per-simulation max drawdown = max(running_max - equity)
    running_max = np.maximum.accumulate(equity, axis=1)
    drawdown = running_max - equity
    max_dd = drawdown.max(axis=1)

    # Probability of ruin
    if ruin_threshold is not None and ruin_threshold > 0:
        min_equity = equity.min(axis=1)
        pct_ruined = float(np.mean(min_equity <= -float(ruin_threshold)) * 100.0)
    else:
        pct_ruined = 0.0

    result = {
        "n_simulations": int(n_simulations),
        "n_trades_per_sim": int(n_trades),
        "mean_final_pnl": float(np.mean(final_pnl)),
        "median_final_pnl": float(np.median(final_pnl)),
        "std_final_pnl": float(np.std(final_pnl, ddof=1)) if final_pnl.size > 1 else 0.0,
        "p5_final_pnl": float(np.percentile(final_pnl, 5)),
        "p25_final_pnl": float(np.percentile(final_pnl, 25)),
        "p75_final_pnl": float(np.percentile(final_pnl, 75)),
        "p95_final_pnl": float(np.percentile(final_pnl, 95)),
        "mean_max_dd": float(np.mean(max_dd)),
        "p50_max_dd": float(np.percentile(max_dd, 50)),
        "p95_max_dd": float(np.percentile(max_dd, 95)),
        "p99_max_dd": float(np.percentile(max_dd, 99)),
        "pct_profitable": float(np.mean(final_pnl > 0) * 100.0),
        "pct_ruined": pct_ruined,
        # VaR/CVaR on the FINAL-PnL distribution at 95%
        "var_95": historical_var(final_pnl.tolist(), 0.95),
        "cvar_95": historical_cvar(final_pnl.tolist(), 0.95),
        "seed": int(seed),
    }
    return result


def _empty_result(n_sims, n_trades, seed):
    return {
        "n_simulations": int(n_sims), "n_trades_per_sim": int(n_trades),
        "mean_final_pnl": 0.0, "median_final_pnl": 0.0, "std_final_pnl": 0.0,
        "p5_final_pnl": 0.0, "p25_final_pnl": 0.0, "p75_final_pnl": 0.0, "p95_final_pnl": 0.0,
        "mean_max_dd": 0.0, "p50_max_dd": 0.0, "p95_max_dd": 0.0, "p99_max_dd": 0.0,
        "pct_profitable": 0.0, "pct_ruined": 0.0,
        "var_95": 0.0, "cvar_95": 0.0,
        "seed": int(seed),
    }


def simulate_equity_curve(returns: Sequence[float], n_trades: int, seed: int = 42) -> list:
    """Generate ONE bootstrap equity curve. Use for visualization (e.g. plot 50 curves)."""
    arr = np.asarray(list(returns), dtype=float)
    if arr.size < 2 or n_trades < 1:
        return [0.0]
    rng = np.random.default_rng(seed)
    sample = rng.choice(arr, size=n_trades, replace=True)
    return np.cumsum(sample).tolist()


def simulate_percentile_bands(returns: Sequence[float],
                               n_trades: Optional[int] = None,
                               n_simulations: int = 1_000,
                               percentiles: Sequence[float] = (5, 25, 50, 75, 95),
                               seed: int = 42) -> dict:
    """Per-step percentile bands for a fan chart (roadmap #8).

    Resamples `returns` with replacement to build `n_simulations` synthetic
    equity curves of length `n_trades`, then computes the requested
    `percentiles` *at every step* of the curve (not just the final value).
    Output shape is exactly what a fan chart wants: one length-`n_trades`
    array per percentile.

    Also returns the same scalar summary that `bootstrap_simulation`
    exposes (final-PnL percentiles, P(profit), P95 max-DD) so the caller
    doesn't have to run both. ~50 ms for 1000 sims × 80 trades in numpy.

    Returns ``{n_simulations, n_trades, percentiles: [...] , bands: {
    "p5": [...], "p25": [...], "p50": [...], "p75": [...], "p95": [...]},
    summary: {mean_final, median_final, p5_final, p25_final, p75_final,
    p95_final, pct_profitable, mean_max_dd, p50_max_dd, p95_max_dd}}``.
    """
    arr = np.asarray(list(returns) if returns else [], dtype=float)
    if arr.size < 2:
        return _empty_bands(n_simulations, n_trades or 0, list(percentiles), seed)

    n_trades = int(n_trades or arr.size)
    if n_trades < 1:
        return _empty_bands(n_simulations, n_trades, list(percentiles), seed)

    rng = np.random.default_rng(seed)
    sims = rng.choice(arr, size=(int(n_simulations), n_trades), replace=True)
    equity = np.cumsum(sims, axis=1)                # (n_sims, n_trades)
    # Percentile across simulations, at every step (axis=0).
    pct = np.asarray(list(percentiles), dtype=float)
    bands_arr = np.percentile(equity, pct, axis=0)  # (len(pct), n_trades)

    # Summary stats — keep parity with `bootstrap_simulation` so callers can
    # decide which to surface without running both.
    final_pnl = equity[:, -1]
    running_max = np.maximum.accumulate(equity, axis=1)
    max_dd = (running_max - equity).max(axis=1)

    # Round to 4 dp for compact JSON; the chart can't read more anyway.
    bands_dict = {
        f"p{int(p)}" if float(p).is_integer() else f"p{p}":
            [round(float(v), 4) for v in bands_arr[i].tolist()]
        for i, p in enumerate(pct)
    }

    return {
        "n_simulations": int(n_simulations),
        "n_trades":      int(n_trades),
        "percentiles":   [float(p) for p in pct],
        "bands":         bands_dict,
        "summary": {
            "mean_final":     float(np.mean(final_pnl)),
            "median_final":   float(np.median(final_pnl)),
            "p5_final":       float(np.percentile(final_pnl, 5)),
            "p25_final":      float(np.percentile(final_pnl, 25)),
            "p75_final":      float(np.percentile(final_pnl, 75)),
            "p95_final":      float(np.percentile(final_pnl, 95)),
            "pct_profitable": float(np.mean(final_pnl > 0) * 100.0),
            "mean_max_dd":    float(np.mean(max_dd)),
            "p50_max_dd":     float(np.percentile(max_dd, 50)),
            "p95_max_dd":     float(np.percentile(max_dd, 95)),
        },
        "seed": int(seed),
    }


def _empty_bands(n_sims, n_trades, percentiles, seed):
    zeros = [0.0] * max(0, int(n_trades))
    return {
        "n_simulations": int(n_sims),
        "n_trades":      int(n_trades),
        "percentiles":   [float(p) for p in percentiles],
        "bands": {
            (f"p{int(p)}" if float(p).is_integer() else f"p{p}"): list(zeros)
            for p in percentiles
        },
        "summary": {
            "mean_final": 0.0, "median_final": 0.0,
            "p5_final": 0.0, "p25_final": 0.0, "p75_final": 0.0, "p95_final": 0.0,
            "pct_profitable": 0.0, "mean_max_dd": 0.0,
            "p50_max_dd": 0.0, "p95_max_dd": 0.0,
        },
        "seed": int(seed),
    }


# ─── CLI ──────────────────────────────────────────────────────────────────────

def _cli():
    """Run a backtest first, then bootstrap-simulate its PnL series."""
    args = sys.argv[1:]
    bars = 500
    n_sims = 10_000
    seed = 42
    ruin = None
    min_conf = 65
    n_trades_per_sim = None
    backtest_only = False

    i = 0
    while i < len(args):
        a = args[i]
        if a == "--bars" and i + 1 < len(args):
            bars = int(args[i + 1]); i += 2; continue
        if a == "--n-sims" and i + 1 < len(args):
            n_sims = int(args[i + 1]); i += 2; continue
        if a == "--seed" and i + 1 < len(args):
            seed = int(args[i + 1]); i += 2; continue
        if a == "--ruin" and i + 1 < len(args):
            ruin = float(args[i + 1]); i += 2; continue
        if a == "--min-conf" and i + 1 < len(args):
            min_conf = int(args[i + 1]); i += 2; continue
        if a == "--n-trades" and i + 1 < len(args):
            n_trades_per_sim = int(args[i + 1]); i += 2; continue
        if a == "--backtest-only":
            backtest_only = True; i += 1; continue
        if a in ("-h", "--help"):
            print(__doc__); return
        i += 1

    from xtrade.quant.backtest import backtest

    print(f"Step 1/2: Backtesting {bars} H4 bars (min_conf={min_conf}) ...")
    bt = backtest(bars=bars, min_confidence=min_conf)
    pnls = [t["profit"] for t in bt.trades]
    if not pnls:
        print("Backtest produced 0 trades. Nothing to bootstrap. Loosen --min-conf or use more --bars.")
        return
    print(f"  -> {len(pnls)} closed trades, net ${bt.stats['net_pnl']:.2f}, "
          f"WR {bt.stats['win_rate']:.1f}%, PF {bt.stats['profit_factor']}")

    if backtest_only:
        return

    print(f"\nStep 2/2: Bootstrapping {n_sims:,} simulations of "
          f"{n_trades_per_sim or len(pnls)} trades each (seed={seed}) ...")
    mc = bootstrap_simulation(pnls,
                                n_trades=n_trades_per_sim,
                                n_simulations=n_sims,
                                ruin_threshold=ruin,
                                seed=seed)

    print("")
    print("─── Final-PnL distribution ──────────────────────────────────────")
    print(f"  mean         : ${mc['mean_final_pnl']:>10,.2f}")
    print(f"  median       : ${mc['median_final_pnl']:>10,.2f}")
    print(f"  std          : ${mc['std_final_pnl']:>10,.2f}")
    print(f"  p5  (worst)  : ${mc['p5_final_pnl']:>10,.2f}")
    print(f"  p25          : ${mc['p25_final_pnl']:>10,.2f}")
    print(f"  p75          : ${mc['p75_final_pnl']:>10,.2f}")
    print(f"  p95  (best)  : ${mc['p95_final_pnl']:>10,.2f}")
    print(f"  P(profit)    : {mc['pct_profitable']:>10.1f}%")
    if ruin is not None:
        print(f"  P(ruin <-${ruin:.0f}): {mc['pct_ruined']:>10.1f}%")
    print("")
    print("─── Max-Drawdown distribution ───────────────────────────────────")
    print(f"  mean         : ${mc['mean_max_dd']:>10,.2f}")
    print(f"  p50          : ${mc['p50_max_dd']:>10,.2f}")
    print(f"  p95  (severe): ${mc['p95_max_dd']:>10,.2f}")
    print(f"  p99  (rare)  : ${mc['p99_max_dd']:>10,.2f}")
    print("")
    print("─── VaR / CVaR (on simulated final-PnL distribution) ────────────")
    print(f"  VaR_95       : ${mc['var_95']:>10,.2f}")
    print(f"  CVaR_95      : ${mc['cvar_95']:>10,.2f}")


if __name__ == "__main__":
    _cli()
