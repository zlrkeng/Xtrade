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


# ── parameter spaces (per strategy) ──────────────────────────────────────────
# Each entry: (suggest_fn(trial) -> (strat_params, engine_overrides),
#              from_dict_fn(best_params) -> (strat_params, engine_overrides)).

def _suggest_kama(trial) -> tuple[dict, dict]:
    strat = {
        "kama_fast": (kf := trial.suggest_int("kama_fast", 3, 15)),
        "kama_slow": kf + trial.suggest_int("kama_gap", 8, 35),   # slow = fast + gap
        "bb_nbdev": trial.suggest_float("bb_nbdev", 1.5, 3.0),
    }
    return strat, {"sl_atr_mult": trial.suggest_float("sl_atr_mult", 2.0, 4.0),
                   "tp_stop": trial.suggest_float("tp_stop", 0.20, 0.60)}


def _from_dict_kama(d: dict) -> tuple[dict, dict]:
    strat = {"kama_fast": d["kama_fast"], "kama_slow": d["kama_fast"] + d["kama_gap"],
             "bb_nbdev": d["bb_nbdev"]}
    return strat, {"sl_atr_mult": d["sl_atr_mult"], "tp_stop": d["tp_stop"]}


def _suggest_tstrend(trial) -> tuple[dict, dict]:
    strat = {
        "lookback": trial.suggest_int("lookback", 20, 120),
        "t_threshold": trial.suggest_float("t_threshold", 1.0, 3.0),
        "vol_window": trial.suggest_int("vol_window", 10, 42),
        "target_ann_vol": trial.suggest_float("target_ann_vol", 0.10, 0.30),
    }
    return strat, {"sl_atr_mult": trial.suggest_float("sl_atr_mult", 2.0, 4.0),
                   "tp_stop": trial.suggest_float("tp_stop", 0.20, 0.60)}


def _from_dict_tstrend(d: dict) -> tuple[dict, dict]:
    strat = {"lookback": d["lookback"], "t_threshold": d["t_threshold"],
             "vol_window": d["vol_window"], "target_ann_vol": d["target_ann_vol"]}
    return strat, {"sl_atr_mult": d["sl_atr_mult"], "tp_stop": d["tp_stop"]}


def _suggest_xs(trial) -> tuple[dict, dict]:
    # cross-sectional momentum: no per-asset SL/TP (risk lives in the weights),
    # so the engine-override dict is empty. lookback kept < OOS fold length.
    strat = {
        "lookback": trial.suggest_int("lookback", 20, 90),
        "n_side": trial.suggest_int("n_side", 2, 4),      # assets per long/short leg
        "vol_window": trial.suggest_int("vol_window", 10, 42),
        "rebal_days": trial.suggest_int("rebal_days", 5, 42),
        "target_gross": trial.suggest_float("target_gross", 0.5, 2.0),
    }
    return strat, {}


def _from_dict_xs(d: dict) -> tuple[dict, dict]:
    return ({"lookback": d["lookback"], "n_side": d["n_side"],
             "vol_window": d["vol_window"], "rebal_days": d["rebal_days"],
             "target_gross": d["target_gross"]}, {})


def _suggest_liqsweep(trial) -> tuple[dict, dict]:
    strat = {
        "swing_k": trial.suggest_int("swing_k", 2, 5),
        "lookback_w": trial.suggest_int("lookback_w", 10, 60),
        "max_hold": trial.suggest_int("max_hold", 5, 20),
    }
    return strat, {}


def _from_dict_liqsweep(d: dict) -> tuple[dict, dict]:
    return ({"swing_k": d["swing_k"], "lookback_w": d["lookback_w"],
             "max_hold": d["max_hold"]}, {})


_SEARCH = {
    "kama_bbands_v1": (_suggest_kama, _from_dict_kama),
    "ts_trend_significance_v1": (_suggest_tstrend, _from_dict_tstrend),
    "xs_momentum_v1": (_suggest_xs, _from_dict_xs),
    "liquidity_sweep_v1": (_suggest_liqsweep, _from_dict_liqsweep),
}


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


# ── data-access shims: drive a single-asset df OR a multi-asset MarketData ────

def _data_len(data) -> int:
    return len(data)


def _data_slice(data, a: int, b: int):
    if hasattr(data, "slice"):                       # MarketData panel
        return data.slice(a, b)
    return data.iloc[a:b].reset_index(drop=True)     # single-asset frame (unchanged)


def _data_time(data, i):
    if hasattr(data, "time"):                        # MarketData panel
        return data.time[i]
    return data.iloc[i]["time"]                      # single-asset frame (unchanged)


def _evaluate(df, strat_params, engine, strategy_name, base_cfg):
    strat = build_strategy(strategy_name, strat_params)
    sigs = strat.generate_signals(df)
    if sigs.weights is not None:                      # cross-sectional path
        active = int((sigs.weights.abs().to_numpy() > 0).any(axis=1).sum())
        if active == 0:
            return None, 0
        return bt.run(df, sigs, replace(base_cfg, **engine)), active
    if int(sigs.entries.sum()) == 0:                  # single-asset: no trades
        return None, 0
    cfg = replace(base_cfg, **engine)
    return bt.run(df, sigs, cfg), int(sigs.entries.sum())


def _make_objective(df_is, strategy_name, base_cfg, cfg):
    suggest_fn = _SEARCH[strategy_name][0]
    rng = np.random.default_rng(cfg.seed)   # deterministic per fold
    def objective(trial):
        sp, eng = suggest_fn(trial)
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
    folds = _folds(_data_len(df), cfg)
    if not folds:
        raise ValueError(
            f"no folds for n={_data_len(df)}; reduce is_len/oos_len ({cfg.is_len}/{cfg.oos_len})")

    rows, oos_segments = [], []
    for i, (is0, is1, oos0, oos1) in enumerate(folds):
        df_is = _data_slice(df, is0, is1)
        df_oos = _data_slice(df, oos0, oos1)

        study = optuna.create_study(direction="maximize",
                                    sampler=TPESampler(seed=cfg.seed))
        study.optimize(_make_objective(df_is, strategy_name, base_cfg, cfg),
                       n_trials=cfg.n_trials)

        sp, eng = _SEARCH[strategy_name][1](study.best_params)
        pf_oos, n_oos = _evaluate(df_oos, sp, eng, strategy_name, base_cfg)
        oos_calmar = _calmar(pf_oos) if pf_oos is not None else float("nan")
        oos_ret = float(pf_oos.total_return()) * 100 if pf_oos is not None else 0.0
        if pf_oos is not None:
            oos_segments.append(portfolio_returns(pf_oos))

        # strategy-agnostic chosen-params summary (compact)
        chosen = {**sp, **eng}
        params_str = " ".join(f"{k}={round(v, 2) if isinstance(v, float) else v}"
                              for k, v in chosen.items())
        rows.append({
            "fold": i + 1,
            "is_start": _data_time(df, is0).date(),
            "is_end": _data_time(df, is1 - 1).date(),
            "oos_start": _data_time(df, oos0).date(),
            "oos_end": _data_time(df, oos1 - 1).date(),
            "params": params_str,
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
