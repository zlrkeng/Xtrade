"""Walk-forward optimization — Optuna search + MANDATORY out-of-sample gate.

The institutional discipline: optimizing on the full sample maximizes a
curve-fitted *mirage*. Instead we walk forward — Optuna maximizes the **Calmar
ratio** on each IN-SAMPLE (IS) window, the winning params are then applied to the
immediately-following, never-seen OUT-OF-SAMPLE (OOS) window, and only the OOS
results count. Two scheme options (``mode``):

  * ``rolling``    — fixed-size IS window slides forward (adapts to regime).
  * ``expanding``  — anchored IS grows from t0 (more data, less adaptive).

Headline outputs:
  * per-fold IS vs OOS Calmar + the chosen params,
  * **Walk-Forward Efficiency (WFE) = mean(OOS Calmar) / mean(IS Calmar)** — the
    degradation factor; ≪1 ⇒ overfitting, ≈1 ⇒ the edge survives unseen data,
  * a **stitched continuous OOS equity curve** = how "optimize-then-trade" would
    actually have performed live.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Optional

import numpy as np
import optuna
import pandas as pd
import quantstats as qs
from optuna.samplers import TPESampler

from ..engine import backtester as bt
from ..engine.config import BacktestConfig
from ..reporting.tearsheet import portfolio_returns
from ..strategies.registry import build_strategy

optuna.logging.set_verbosity(optuna.logging.WARNING)


@dataclass
class WFConfig:
    mode: str = "rolling"      # "rolling" | "expanding"
    is_len: int = 378          # ~1.5y in-sample
    oos_len: int = 63          # ~1 quarter out-of-sample
    step: int = 63             # advance per fold (== oos_len ⇒ contiguous OOS)
    n_trials: int = 40
    seed: int = 42
    # ── robust (block-bootstrap) parameter selection (paper 1.5) ──
    robust: bool = False       # optimize a worst-case percentile instead of point Calmar
    n_boot: int = 200          # bootstrap resamples per trial
    block: int = 20            # moving-block length (preserves momentum autocorrelation)
    robust_alpha: float = 0.20  # percentile of the bootstrap Calmar distribution (worst-case)


@dataclass
class WFResult:
    folds: pd.DataFrame
    oos_returns: pd.Series
    aggregate: dict
    wfe: float
    cfg: WFConfig


# ── parameter space (strategy + risk) ────────────────────────────────────────

def _suggest(trial) -> tuple[dict, dict]:
    """Sample (strategy_params, engine_overrides)."""
    kama_fast = trial.suggest_int("kama_fast", 3, 15)
    kama_gap = trial.suggest_int("kama_gap", 8, 35)          # slow = fast + gap
    bb_nbdev = trial.suggest_float("bb_nbdev", 1.5, 3.0)
    sl_mult = trial.suggest_float("sl_atr_mult", 2.0, 4.0)
    tp_stop = trial.suggest_float("tp_stop", 0.20, 0.60)
    return _assemble(kama_fast, kama_gap, bb_nbdev, sl_mult, tp_stop)


def _assemble(kama_fast, kama_gap, bb_nbdev, sl_mult, tp_stop) -> tuple[dict, dict]:
    strat = {"kama_fast": kama_fast, "kama_slow": kama_fast + kama_gap,
             "bb_nbdev": bb_nbdev}
    engine = {"sl_atr_mult": sl_mult, "tp_stop": tp_stop}
    return strat, engine


def _params_from_dict(d: dict) -> tuple[dict, dict]:
    return _assemble(d["kama_fast"], d["kama_gap"], d["bb_nbdev"],
                     d["sl_atr_mult"], d["tp_stop"])


# ── evaluation ───────────────────────────────────────────────────────────────

def _calmar(pf) -> float:
    try:
        r = portfolio_returns(pf)
        if (r == 0).all():
            return -10.0
        c = float(qs.stats.calmar(r))
        return c if np.isfinite(c) else -10.0
    except Exception:
        return -10.0


def _calmar_from_returns(r: np.ndarray) -> float:
    """Calmar (CAGR / |MaxDD|) from a raw daily-return array. NaN-safe."""
    if r.size < 5:
        return -10.0
    eq = np.cumprod(1.0 + r)
    if eq[-1] <= 0:
        return -10.0
    cagr = eq[-1] ** (252.0 / r.size) - 1.0
    dd = eq / np.maximum.accumulate(eq) - 1.0
    mdd = dd.min()
    if mdd >= 0:
        return 10.0 if cagr > 0 else 0.0
    return float(cagr / abs(mdd))


def _robust_calmar(pf, n_boot: int, block: int, alpha: float, rng) -> float:
    """Worst-case (alpha-percentile) Calmar over MOVING-BLOCK bootstraps of the
    strategy's daily returns (paper 1.5). Block resampling preserves the
    serial correlation that momentum *is* — a plain iid bootstrap would destroy it.
    """
    r = portfolio_returns(pf).to_numpy()
    T = r.size
    if T < block + 5:
        return _calmar_from_returns(r)
    n_blocks = int(np.ceil(T / block))
    vals = np.empty(n_boot)
    for b in range(n_boot):
        starts = rng.integers(0, T, size=n_blocks)
        idx = ((starts[:, None] + np.arange(block)[None, :]) % T).ravel()[:T]
        vals[b] = _calmar_from_returns(r[idx])
    return float(np.percentile(vals, alpha * 100.0))


def _evaluate(df, strat_params, engine, strategy_name, base_cfg):
    strat = build_strategy(strategy_name, strat_params)
    sigs = strat.generate_signals(df)
    if int(sigs.entries.sum()) == 0:          # degenerate: no trades
        return None, 0
    cfg = replace(base_cfg, **engine)
    return bt.run(df, sigs, cfg), int(sigs.entries.sum())


def _make_objective(df_is, strategy_name, base_cfg, cfg):
    rng = np.random.default_rng(cfg.seed)   # deterministic per fold
    def objective(trial):
        sp, eng = _suggest(trial)
        pf, _ = _evaluate(df_is, sp, eng, strategy_name, base_cfg)
        if pf is None:
            return -10.0
        if cfg.robust:
            return _robust_calmar(pf, cfg.n_boot, cfg.block, cfg.robust_alpha, rng)
        return _calmar(pf)
    return objective


# ── folds ────────────────────────────────────────────────────────────────────

def _folds(n: int, cfg: WFConfig):
    out, k = [], 0
    while True:
        is0 = 0 if cfg.mode == "expanding" else k * cfg.step
        is1 = (cfg.is_len + k * cfg.step) if cfg.mode == "expanding" else is0 + cfg.is_len
        oos0, oos1 = is1, is1 + cfg.oos_len
        if oos1 > n:
            break
        out.append((is0, is1, oos0, oos1))
        k += 1
    return out


# ── driver ───────────────────────────────────────────────────────────────────

def run_walk_forward(df: pd.DataFrame, strategy_name: str = "kama_bbands_v1",
                     cfg: Optional[WFConfig] = None,
                     base_cfg: Optional[BacktestConfig] = None) -> WFResult:
    cfg = cfg or WFConfig()
    base_cfg = base_cfg or BacktestConfig.zero_cost()
    folds = _folds(len(df), cfg)
    if not folds:
        raise ValueError(
            f"no folds for n={len(df)}; reduce is_len/oos_len ({cfg.is_len}/{cfg.oos_len})")

    rows, oos_segments = [], []
    for i, (is0, is1, oos0, oos1) in enumerate(folds):
        df_is = df.iloc[is0:is1].reset_index(drop=True)
        df_oos = df.iloc[oos0:oos1].reset_index(drop=True)

        study = optuna.create_study(direction="maximize",
                                    sampler=TPESampler(seed=cfg.seed))
        study.optimize(_make_objective(df_is, strategy_name, base_cfg, cfg),
                       n_trials=cfg.n_trials)

        sp, eng = _params_from_dict(study.best_params)
        pf_oos, n_oos = _evaluate(df_oos, sp, eng, strategy_name, base_cfg)
        oos_calmar = _calmar(pf_oos) if pf_oos is not None else float("nan")
        oos_ret = float(pf_oos.total_return()) * 100 if pf_oos is not None else 0.0
        if pf_oos is not None:
            oos_segments.append(portfolio_returns(pf_oos))

        rows.append({
            "fold": i + 1,
            "is_start": df.iloc[is0]["time"].date(),
            "is_end": df.iloc[is1 - 1]["time"].date(),
            "oos_start": df.iloc[oos0]["time"].date(),
            "oos_end": df.iloc[oos1 - 1]["time"].date(),
            "k_fast": sp["kama_fast"], "k_slow": sp["kama_slow"],
            "nbdev": round(sp["bb_nbdev"], 2), "sl_x": round(eng["sl_atr_mult"], 2),
            "tp": round(eng["tp_stop"], 2),
            "IS_calmar": round(float(study.best_value), 3),
            "OOS_calmar": round(oos_calmar, 3),
            "OOS_ret%": round(oos_ret, 2), "OOS_trades": n_oos,
        })

    fdf = pd.DataFrame(rows)
    oos_returns = pd.concat(oos_segments) if oos_segments else pd.Series(dtype=float)
    oos_returns = oos_returns[~oos_returns.index.duplicated(keep="first")]

    aggregate: dict = {}
    if len(oos_returns):
        aggregate = {
            "OOS_stitched_calmar": float(qs.stats.calmar(oos_returns)),
            "OOS_stitched_sharpe": float(qs.stats.sharpe(oos_returns)),
            "OOS_stitched_maxdd%": float(qs.stats.max_drawdown(oos_returns)) * 100,
            "OOS_total_return%": float((oos_returns.add(1).prod() - 1) * 100),
            "OOS_folds_positive": int((fdf["OOS_calmar"] > 0).sum()),
            "n_folds": len(fdf),
        }

    mean_is = float(fdf["IS_calmar"].mean())
    mean_oos = float(fdf["OOS_calmar"].mean())
    wfe = (mean_oos / mean_is) if mean_is > 0 else float("nan")
    return WFResult(folds=fdf, oos_returns=oos_returns, aggregate=aggregate,
                    wfe=wfe, cfg=cfg)
