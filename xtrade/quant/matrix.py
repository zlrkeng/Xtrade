"""Quant team — adaptive Matrix probability layer (EWMA + Wilson CI).

Architectural rule (enforced here):
    ATLAS price-structural logic lives in ``xtrade.quant.probability``
    (``calc_level_probs``, ``calc_step_probs``). It must remain untouched.
    The Matrix is allowed to evolve, but it must NOT call into ATLAS — any
    future change to Matrix math therefore cannot ripple into ATLAS by
    construction. We re-implement touch counting independently below; only
    ``calc_pivot`` is shared, and that is a pure geometric primitive, not
    ATLAS logic.

What the Matrix delivers on top of the old static frequentist count:

1. **EWMA weighting.** Recent bars get exponentially more weight; α is
   derived from a half-life (default 60 daily bars) and scaled per
   volatility regime (LOW 0.5× ... EXTREME 2.5×). Structural shifts in
   XAU/USD therefore fade old data automatically — no manual retune.

2. **Kish effective sample size.** ``N_eff = (Σwᵢ)² / Σwᵢ²``. Uniform-weight
   degenerate case → N_eff = N. EWMA-weighted at default α → N_eff ≈ 0.62·N
   for a 250-bar window. This is what enters the CI.

3. **Wilson score interval.** Each level reports a confidence-adjusted
   probability = lower bound of the Wilson interval at z=1.96 (95% CI).
   By construction, 67% from 50 samples reports a smaller integer than
   67% from 250 samples (the small-sample penalty the spec demands).

Backward-compatibility:
    ``calc_matrix_probs`` still returns ``(probs, counts, eligible, total)``.
    The ints in ``probs`` are now Wilson lower bounds, ``eligible`` is N_eff
    rounded to int. The richer payload (point estimate, CI bounds, α used,
    regime label) is available via ``calc_matrix_probs_full``.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, NamedTuple, Optional

from xtrade.quant.indicators import calc_pivot

if TYPE_CHECKING:  # pragma: no cover — type-check only, no runtime import cost
    import pandas as pd


# ─── Configuration ───────────────────────────────────────────────────────────

# α-multiplier per volatility regime. Higher multiplier → faster decay →
# more weight on recent bars → smaller N_eff → wider Wilson CI → more
# conservative reported probability. This is the Matrix's structural-shift
# adaptation mechanism.
REGIME_DECAY_MULT: dict[str, float] = {
    "LOW":     0.5,
    "NORMAL":  1.0,
    "HIGH":    1.5,
    "EXTREME": 2.5,
}


@dataclass(frozen=True)
class MatrixConfig:
    """Tunables for the adaptive Matrix.

    Attributes
    ----------
    half_life_bars : int
        EWMA half-life in bars. α = ln(2) / half_life_bars. Default 60 means
        a sample 60 bars old contributes half as much as the newest bar
        (before regime scaling).
    z : float
        Confidence z-score for the Wilson interval. 1.96 → 95% CI;
        1.645 → 90%; 2.576 → 99%.
    regime_decay_mult : dict[str, float]
        Per-regime multiplier on the base α. Tighter regimes (EXTREME) use
        larger multipliers → shorter memory.
    sample_cap : float
        Upper bound on N_eff as a fraction of nominal eligible bars
        (defensive against numerical edge cases). Must be in (0, 1].
    """
    half_life_bars: int = 60
    z: float = 1.96
    regime_decay_mult: dict = field(default_factory=lambda: dict(REGIME_DECAY_MULT))
    sample_cap: float = 1.0


DEFAULT_CONFIG = MatrixConfig()


# ─── Wilson score interval (binomial proportion CI) ──────────────────────────

def wilson_score_interval(p_hat: float, n_eff: float,
                          z: float = 1.96) -> tuple[float, float, float]:
    """Wilson score interval for a binomial proportion.

    Returns
    -------
    (center, lower, upper) all in [0, 1].

    The Wilson interval is bias-corrected and stays inside [0, 1] even for
    extreme p̂ or small n. For n_eff ≤ 0 or non-finite inputs, returns
    (0, 0, 0) defensively rather than raising.
    """
    if not (math.isfinite(p_hat) and math.isfinite(n_eff)) or n_eff <= 0:
        return 0.0, 0.0, 0.0
    p = min(1.0, max(0.0, p_hat))
    z2 = z * z
    denom = 1.0 + z2 / n_eff
    center = (p + z2 / (2.0 * n_eff)) / denom
    half = (z * math.sqrt(p * (1.0 - p) / n_eff + z2 / (4.0 * n_eff * n_eff))) / denom
    lo = max(0.0, center - half)
    hi = min(1.0, center + half)
    return center, lo, hi


# ─── EWMA weighting + Kish N_eff ─────────────────────────────────────────────

def _ewma_weights(n: int, alpha: float) -> list[float]:
    """EWMA weights for ``n`` samples ordered oldest → newest.

    ``w_i = (1 - alpha) ** (n - 1 - i)`` so the newest sample has weight 1.0.
    Returns uniform weights if α is outside (0, 1) — defensive only.
    """
    if n <= 0:
        return []
    if alpha <= 0.0 or alpha >= 1.0:
        return [1.0] * n
    decay = 1.0 - alpha
    return [decay ** (n - 1 - i) for i in range(n)]


def _resolve_alpha(half_life_bars: int, regime: Optional[str],
                   regime_mult: dict) -> tuple[float, str]:
    """Resolve EWMA α from half-life and regime label.

    Returns ``(alpha, regime_label_used)``.
    """
    label = (regime or "NORMAL").upper()
    if half_life_bars <= 0:
        return 0.0, label
    base = math.log(2.0) / half_life_bars
    mult = regime_mult.get(label, regime_mult.get("NORMAL", 1.0))
    alpha = base * mult
    # Clamp to a sane numerical range: too small α → no decay at all
    # (acceptable, just uniform); too large → near-zero memory (clip at 0.5
    # so we still average a few bars).
    alpha = min(max(alpha, 0.0), 0.5)
    return alpha, label


def _kish_n_eff(weights: list[float]) -> float:
    """Kish effective sample size. Uniform weights → returns len(weights)."""
    s1 = 0.0
    s2 = 0.0
    for w in weights:
        s1 += w
        s2 += w * w
    return (s1 * s1) / s2 if s2 > 0 else 0.0


# ─── Touch counting (independent of ATLAS) ───────────────────────────────────

_LEVEL_KEYS: list[str] = [
    "pR1", "pR2", "pR3", "pS1", "pS2", "pS3",
    "pMR1", "pMR2", "pMR3", "pMS1", "pMS2", "pMS3", "pPivot",
]


def _per_bar_levels(prev_bar) -> tuple[dict, dict]:
    """Pivots + mid-levels for one bar, derived from the previous bar.

    Mirrors the geometry used by ATLAS but lives here so the Matrix code
    path is decoupled. The only shared primitive is ``calc_pivot``, which
    is a pure pivot formula, not ATLAS logic.
    """
    p_row = calc_pivot(prev_bar)
    mr = {
        "MR1": (p_row["P"] + p_row["R1"]) / 2.0,
        "MR2": (p_row["R1"] + p_row["R2"]) / 2.0,
        "MR3": (p_row["R2"] + p_row["R3"]) / 2.0,
        "MS1": (p_row["S1"] + p_row["P"]) / 2.0,
        "MS2": (p_row["S2"] + p_row["S1"]) / 2.0,
        "MS3": (p_row["S3"] + p_row["S2"]) / 2.0,
    }
    return p_row, mr


def _touch_flags(prev_bar, curr_bar) -> dict[str, int]:
    """1/0 touch flags for every Matrix level on one bar."""
    p_row, mr = _per_bar_levels(prev_bar)
    H = curr_bar["high"]
    L = curr_bar["low"]
    return {
        "pR1":    1 if H >= p_row["R1"] else 0,
        "pR2":    1 if H >= p_row["R2"] else 0,
        "pR3":    1 if H >= p_row["R3"] else 0,
        "pS1":    1 if L <= p_row["S1"] else 0,
        "pS2":    1 if L <= p_row["S2"] else 0,
        "pS3":    1 if L <= p_row["S3"] else 0,
        "pMR1":   1 if H >= mr["MR1"] else 0,
        "pMR2":   1 if H >= mr["MR2"] else 0,
        "pMR3":   1 if H >= mr["MR3"] else 0,
        "pMS1":   1 if L <= mr["MS1"] else 0,
        "pMS2":   1 if L <= mr["MS2"] else 0,
        "pMS3":   1 if L <= mr["MS3"] else 0,
        "pPivot": 1 if L <= p_row["P"] <= H else 0,
    }


# ─── Public API: touch probabilities ─────────────────────────────────────────

class MatrixResult(NamedTuple):
    """Rich Matrix payload.

    Field order is chosen so that the legacy unpacking pattern
    ``probs, counts, eligible, total = result[:4]`` keeps working — the
    first four positions match the old tuple exactly.
    """
    probs: dict           # Wilson lower bound as int %, confidence-adjusted
    counts: dict          # raw integer touch counts (no weighting)
    eligible: int         # Kish N_eff rounded to int
    total: int            # nominal walked-bar count
    point_estimate: dict  # float % EWMA point estimate per level
    ci_lower: dict        # float % Wilson lower bound per level
    ci_upper: dict        # float % Wilson upper bound per level
    n_eff: float          # raw Kish N_eff (float, pre-rounding)
    alpha: float          # EWMA α actually used (after regime scaling)
    regime: str           # regime label that selected the α


def calc_matrix_probs_full(df_daily: "pd.DataFrame",
                           piv: Optional[dict] = None,
                           mr_ms: Optional[dict] = None,
                           lookback: int = 250,
                           vol_regime: Optional[str] = None,
                           config: Optional[MatrixConfig] = None) -> MatrixResult:
    """Full adaptive Matrix payload (EWMA-weighted, Wilson CI per level).

    Parameters
    ----------
    df_daily : DataFrame
        Must expose ``high`` / ``low`` / ``close`` columns and support
        ``.tail(n)`` / ``.iloc[i]``. Pandas DataFrame in production.
    piv, mr_ms : dict | None
        Retained in the signature for API parity with the original Matrix
        call sites; not used (per-bar levels are recomputed against the
        rolling previous bar, matching the old semantics).
    lookback : int
        Target window length. The actual walked-bar count is bounded by
        the data available; see ``total`` in the result.
    vol_regime : str | None
        One of LOW / NORMAL / HIGH / EXTREME. ``None`` → NORMAL.
    config : MatrixConfig | None
        Override defaults.

    Notes
    -----
    Decoupled: does not call into ``xtrade.quant.probability``. The only
    shared code is ``calc_pivot``, which is the pure pivot-arithmetic
    primitive (not ATLAS logic).
    """
    cfg = config or DEFAULT_CONFIG
    alpha, regime_used = _resolve_alpha(cfg.half_life_bars, vol_regime,
                                         cfg.regime_decay_mult)

    # Match the old window slicing (lookback + adr_base + 1 then trim si).
    # adr_base is vestigial — there is no ADR filter in Matrix.
    adr_base = 5
    recent = df_daily.tail(lookback + adr_base + 1).reset_index(drop=True)
    n = len(recent)

    empty_int = {k: 0 for k in _LEVEL_KEYS}
    empty_float = {k: 0.0 for k in _LEVEL_KEYS}

    if n < 2:
        return MatrixResult(
            probs=dict(empty_int), counts=dict(empty_int),
            eligible=0, total=0,
            point_estimate=dict(empty_float),
            ci_lower=dict(empty_float),
            ci_upper=dict(empty_float),
            n_eff=0.0, alpha=alpha, regime=regime_used,
        )

    si = max(adr_base, n - lookback)
    bar_indices = list(range(si, n))
    walked = len(bar_indices)

    weights = _ewma_weights(walked, alpha)

    weighted_hits = {k: 0.0 for k in _LEVEL_KEYS}
    raw_counts = {k: 0 for k in _LEVEL_KEYS}
    weight_sum = 0.0
    weight_sum_sq = 0.0

    for w_idx, i in enumerate(bar_indices):
        w = weights[w_idx]
        weight_sum += w
        weight_sum_sq += w * w
        flags = _touch_flags(recent.iloc[i - 1], recent.iloc[i])
        for k, hit in flags.items():
            if hit:
                weighted_hits[k] += w
                raw_counts[k] += 1

    n_eff_raw = (weight_sum * weight_sum) / weight_sum_sq if weight_sum_sq > 0 else 0.0
    n_eff = min(n_eff_raw, walked * cfg.sample_cap)

    point_pct: dict = {}
    ci_lo_pct: dict = {}
    ci_hi_pct: dict = {}
    adj_int_pct: dict = {}
    for k in _LEVEL_KEYS:
        p_hat = (weighted_hits[k] / weight_sum) if weight_sum > 0 else 0.0
        _, lo, hi = wilson_score_interval(p_hat, n_eff, z=cfg.z)
        point_pct[k] = round(p_hat * 100.0, 2)
        ci_lo_pct[k] = round(lo * 100.0, 2)
        ci_hi_pct[k] = round(hi * 100.0, 2)
        adj_int_pct[k] = int(round(lo * 100.0))

    return MatrixResult(
        probs=adj_int_pct,
        counts=raw_counts,
        eligible=int(round(n_eff)),
        total=walked,
        point_estimate=point_pct,
        ci_lower=ci_lo_pct,
        ci_upper=ci_hi_pct,
        n_eff=n_eff,
        alpha=alpha,
        regime=regime_used,
    )


def calc_matrix_probs(df_daily: "pd.DataFrame",
                      piv: Optional[dict] = None,
                      mr_ms: Optional[dict] = None,
                      lookback: int = 250,
                      vol_regime: Optional[str] = None,
                      config: Optional[MatrixConfig] = None
                      ) -> tuple[dict, dict, int, int]:
    """Backward-compatible Matrix entry.

    Returns the legacy 4-tuple ``(probs, counts, eligible, total)``:

    - ``probs`` — Wilson lower bound as int % (was: uniform point estimate)
    - ``counts`` — raw unweighted hits (unchanged semantics)
    - ``eligible`` — Kish N_eff rounded to int (was: raw eligible count)
    - ``total`` — walked-bar count (unchanged)

    For the richer payload (point estimate, CI bounds, α, regime), use
    :func:`calc_matrix_probs_full`.
    """
    r = calc_matrix_probs_full(df_daily, piv, mr_ms, lookback, vol_regime, config)
    return r.probs, r.counts, r.eligible, r.total


# ─── Public API: conditional step probabilities ──────────────────────────────

# (output_key, base_level_flag, joint_level_flag, direction_prefix)
_STEP_DEFS: list[tuple[str, str, str, str]] = [
    ("r1r2",   "pR1",  "pR2",  "up"),
    ("r2r3",   "pR2",  "pR3",  "up"),
    ("s1s2",   "pS1",  "pS2",  "dn"),
    ("s2s3",   "pS2",  "pS3",  "dn"),
    ("mr1mr2", "pMR1", "pMR2", "up"),
    ("mr2mr3", "pMR2", "pMR3", "up"),
    ("ms1ms2", "pMS1", "pMS2", "dn"),
    ("ms2ms3", "pMS2", "pMS3", "dn"),
]


def calc_matrix_steps_full(df_daily: "pd.DataFrame",
                           piv: Optional[dict] = None,
                           lookback: int = 250,
                           vol_regime: Optional[str] = None,
                           config: Optional[MatrixConfig] = None) -> dict:
    """Adaptive conditional-step probabilities with per-step Wilson CI.

    Each step (e.g. R1 → R2) gets its own conditioning sample:
    only bars that touched R1 enter the denominator. EWMA weights apply
    inside that sub-sample, with its own Kish N_eff.

    Returns a dict with legacy ``up_*`` / ``dn_*`` / ``base_*`` keys plus a
    ``_meta`` key carrying the full CI payload per step and the α / regime
    actually used.
    """
    cfg = config or DEFAULT_CONFIG
    alpha, regime_used = _resolve_alpha(cfg.half_life_bars, vol_regime,
                                         cfg.regime_decay_mult)

    adr_base = 5
    recent = df_daily.tail(lookback + adr_base + 1).reset_index(drop=True)
    n = len(recent)

    out: dict = {}
    ci_payload: dict = {}

    if n < 2:
        for key, _bf, _jf, dir_pref in _STEP_DEFS:
            out[f"{dir_pref}_{key}"] = 0.0
            out[f"base_{key}"] = 0
        out["_meta"] = {"alpha": alpha, "regime": regime_used, "ci": {}}
        return out

    si = max(adr_base, n - lookback)
    bar_indices = list(range(si, n))
    weights = _ewma_weights(len(bar_indices), alpha)

    # Pre-compute (weight, flags) per bar so we walk the data once.
    per_bar: list[tuple[float, dict]] = []
    for w_idx, i in enumerate(bar_indices):
        flags = _touch_flags(recent.iloc[i - 1], recent.iloc[i])
        per_bar.append((weights[w_idx], flags))

    for key, base_flag, joint_flag, dir_pref in _STEP_DEFS:
        base_w_sum = 0.0
        base_w_sq = 0.0
        joint_w_sum = 0.0
        raw_base = 0
        for w, flags in per_bar:
            if flags[base_flag]:
                base_w_sum += w
                base_w_sq += w * w
                raw_base += 1
                if flags[joint_flag]:
                    joint_w_sum += w
        n_eff = (base_w_sum * base_w_sum) / base_w_sq if base_w_sq > 0 else 0.0
        n_eff = min(n_eff, raw_base * cfg.sample_cap)
        p_hat = (joint_w_sum / base_w_sum) if base_w_sum > 0 else 0.0
        _, lo, hi = wilson_score_interval(p_hat, n_eff, z=cfg.z)

        out[f"{dir_pref}_{key}"] = round(lo * 100.0, 1)
        out[f"base_{key}"] = raw_base
        ci_payload[key] = {
            "point": round(p_hat * 100.0, 2),
            "lower": round(lo * 100.0, 2),
            "upper": round(hi * 100.0, 2),
            "n_eff": round(n_eff, 2),
            "base_raw": raw_base,
        }

    out["_meta"] = {"alpha": alpha, "regime": regime_used, "ci": ci_payload}
    return out


def calc_matrix_steps(df_daily: "pd.DataFrame",
                      piv: Optional[dict] = None,
                      lookback: int = 250,
                      vol_regime: Optional[str] = None,
                      config: Optional[MatrixConfig] = None) -> dict:
    """Backward-compatible step-Matrix entry.

    Returns the legacy ``up_*`` / ``dn_*`` / ``base_*`` shape. Percentages
    are Wilson lower bounds (confidence-adjusted). For the per-step CI
    payload (point / lower / upper / n_eff), use
    :func:`calc_matrix_steps_full`.
    """
    full = calc_matrix_steps_full(df_daily, piv, lookback, vol_regime, config)
    return {k: v for k, v in full.items() if not k.startswith("_")}
