"""Verdict score → probability calibration (Phase 1, step 2).

Pure: replay records in → calibration model + numbers out. No IO, no
``data_source``/``xtrade.data`` import (an AST purity test pins this).

The composite SG verdict emits a raw ``score`` in [-100, 100], but that number has
never been mapped to what it actually *precedes*. This module fits an empirical,
**monotonic** map from score to:

  * ``P(up)``      — the probability the forward return is positive, and
  * ``E[fwd]``     — the expected forward return,

so a "+45" can be reported as "historically ~58% up, +0.2% expected" instead of an
asserted confidence. The fit is **isotonic** (non-decreasing) via weighted PAVA —
the standard non-parametric calibrator — implemented here in pure numpy (no
sklearn/scipy, matching ``verdict_eval._spearman``). Reliability is a Brier skill
score against the base rate; ``calibrate`` does an honest out-of-sample split
(records from ``replay_verdicts`` are chronological).
"""
from __future__ import annotations

import numpy as np


# ── isotonic fit (weighted pool-adjacent-violators) ──────────────────────────

def _pava(values, weights):
    """Weighted isotonic (non-decreasing) fit. Returns a list the same length as
    ``values``, monotone non-decreasing, minimising weighted squared error."""
    n = len(values)
    if n == 0:
        return []
    # blocks: [weighted_mean, total_weight, span]
    blocks = [[float(values[i]), float(weights[i]) or 1e-9, 1] for i in range(n)]
    i = 0
    while i < len(blocks) - 1:
        if blocks[i][0] <= blocks[i + 1][0]:
            i += 1
            continue
        w = blocks[i][1] + blocks[i + 1][1]
        m = (blocks[i][0] * blocks[i][1] + blocks[i + 1][0] * blocks[i + 1][1]) / w
        blocks[i] = [m, w, blocks[i][2] + blocks[i + 1][2]]
        del blocks[i + 1]
        if i > 0:
            i -= 1
    out = []
    for m, _w, span in blocks:
        out.extend([m] * span)
    return out


def _quantile_edges(scores, n_bins):
    """Quantile bin edges (balanced counts), de-duplicated so a compressed score
    range degrades to fewer bins instead of crashing."""
    edges = np.unique(np.quantile(scores, np.linspace(0.0, 1.0, n_bins + 1)))
    if len(edges) < 2:
        edges = np.array([float(scores.min()), float(scores.min()) + 1e-9])
    return edges


# ── fit ──────────────────────────────────────────────────────────────────────

def _empty_model(scheme):
    return {"centers": [], "p_up": [], "exp_fwd": [], "n": [],
            "base_rate": None, "n_total": 0, "scheme": scheme}


def fit(records, *, n_bins=10, scheme="quantile"):
    """Fit the score→outcome calibration over replay ``records``
    (``{score, fwd_return, …}``). Returns a JSON-able model dict with monotone
    ``p_up`` / ``exp_fwd`` over increasing score ``centers``."""
    if not records:
        return _empty_model(scheme)

    scores = np.array([r["score"] for r in records], dtype=float)
    fwd = np.array([r["fwd_return"] for r in records], dtype=float)
    y = (fwd > 0).astype(float)
    base_rate = float(y.mean())

    if scheme == "fixed":
        from xtrade.quant.verdict_eval import _SCORE_BINS
        edges = np.array(_SCORE_BINS, dtype=float)
    else:
        edges = _quantile_edges(scores, n_bins)

    nb = len(edges) - 1
    idx = np.clip(np.digitize(scores, edges[1:-1], right=False), 0, nb - 1)

    centers, p_up_raw, exp_fwd_raw, counts = [], [], [], []
    for b in range(nb):
        mask = idx == b
        c = int(mask.sum())
        if c == 0:
            continue
        centers.append(float(scores[mask].mean()))
        p_up_raw.append(float(y[mask].mean()))
        exp_fwd_raw.append(float(fwd[mask].mean()))
        counts.append(c)

    p_up = [min(1.0, max(0.0, v)) for v in _pava(p_up_raw, counts)]
    exp_fwd = _pava(exp_fwd_raw, counts)

    return {"centers": centers, "p_up": p_up, "exp_fwd": exp_fwd, "n": counts,
            "base_rate": base_rate, "n_total": len(records), "scheme": scheme}


# ── predict ──────────────────────────────────────────────────────────────────

def _interp(model, score, key, default=None):
    centers = model["centers"]
    ys = model[key]
    if not centers:
        return default
    if len(centers) == 1:
        return float(ys[0])
    return float(np.interp(float(score), centers, ys))   # flat extrapolation past ends


def predict_prob(model, score):
    """Calibrated P(up-move) for a raw score, or None on a degenerate model."""
    v = _interp(model, score, "p_up", default=model.get("base_rate"))
    return None if v is None else min(1.0, max(0.0, v))


def predict_fwd(model, score):
    """Calibrated expected forward return for a raw score, or None."""
    return _interp(model, score, "exp_fwd", default=None)


# ── reliability ──────────────────────────────────────────────────────────────

def reliability(model, records):
    """Brier score of the model on ``records`` + the base-rate baseline and the
    Brier skill score (``1 - brier/base_brier``; > 0 ⇒ beats the base rate)."""
    if not records or model.get("base_rate") is None:
        return {"brier": None, "base_brier": None, "skill": None, "n": 0}
    y = np.array([1.0 if r["fwd_return"] > 0 else 0.0 for r in records])
    p = np.array([predict_prob(model, r["score"]) for r in records], dtype=float)
    brier = float(np.mean((p - y) ** 2))
    base = float(model["base_rate"])
    base_brier = float(np.mean((base - y) ** 2))
    skill = float(1.0 - brier / base_brier) if base_brier > 0 else None
    return {"brier": brier, "base_brier": base_brier, "skill": skill, "n": len(records)}


def calibrate(records, *, holdout=0.3, n_bins=10, scheme="quantile", min_split=40):
    """Fit + measure. Returns ``{model, reliability_oos, n_train, n_test,
    out_of_sample}``. Records are chronological, so the split is an honest forward
    test (fit on the earlier ``1-holdout``, score the later ``holdout``). Falls
    back to in-sample reliability when there aren't enough records to split."""
    model_all = fit(records, n_bins=n_bins, scheme=scheme)
    n = len(records)
    if n < min_split:
        return {"model": model_all, "reliability_oos": reliability(model_all, records),
                "n_train": n, "n_test": 0, "out_of_sample": False}
    k = int(round(n * (1.0 - holdout)))
    train, test = records[:k], records[k:]
    model_tr = fit(train, n_bins=n_bins, scheme=scheme)
    return {"model": model_all, "reliability_oos": reliability(model_tr, test),
            "n_train": len(train), "n_test": len(test), "out_of_sample": True}


def walk_forward(records, *, n_folds=5, min_train_frac=0.35, n_bins=10,
                 scheme="quantile"):
    """Expanding-window out-of-sample evaluation — the honest skill estimate.

    Records are chronological. Grow the train set fold by fold and score the next
    held-out chunk each time, so every prediction is strictly out-of-sample and we
    use far more of the data than a single split. Returns per-fold Brier skills,
    their mean, and a **pooled** Brier skill computed over *all* held-out
    predictions at once (the headline number) — pooled against the realized base
    rate of the held-out set. Falls back to a single split when there are too few
    records to fold.
    """
    n = len(records)
    if n < 60 or n_folds < 2:
        cal = calibrate(records, n_bins=n_bins, scheme=scheme)
        sk = cal["reliability_oos"].get("skill")
        return {"n": n, "n_folds_used": 1 if sk is not None else 0,
                "fold_skills": [sk] if sk is not None else [],
                "mean_skill": sk, "pooled_skill": sk,
                "pooled_n": cal["n_test"], "out_of_sample": cal["out_of_sample"]}

    edges = np.linspace(int(n * min_train_frac), n, n_folds + 1).astype(int)
    fold_skills, pooled_p, pooled_y = [], [], []
    for f in range(n_folds):
        tr_end, te_end = int(edges[f]), int(edges[f + 1])
        if te_end - tr_end < 5 or tr_end < 20:
            continue
        model = fit(records[:tr_end], n_bins=n_bins, scheme=scheme)
        test = records[tr_end:te_end]
        rel = reliability(model, test)
        if rel["skill"] is not None:
            fold_skills.append(rel["skill"])
        for r in test:
            p = predict_prob(model, r["score"])
            if p is not None:
                pooled_p.append(p)
                pooled_y.append(1.0 if r["fwd_return"] > 0 else 0.0)

    pooled_skill = None
    if len(pooled_y) >= 10:
        p_arr, y_arr = np.array(pooled_p), np.array(pooled_y)
        base = float(y_arr.mean())
        brier = float(np.mean((p_arr - y_arr) ** 2))
        base_brier = float(np.mean((base - y_arr) ** 2))
        pooled_skill = float(1.0 - brier / base_brier) if base_brier > 0 else None

    return {"n": n, "n_folds_used": len(fold_skills), "fold_skills": fold_skills,
            "mean_skill": (float(np.mean(fold_skills)) if fold_skills else None),
            "pooled_skill": pooled_skill, "pooled_n": len(pooled_y),
            "out_of_sample": True}


def scenario_call(pooled_skill_by_horizon, *, edge_threshold=0.02):
    """Turn per-horizon out-of-sample skills into the owner's A/B determination —
    honestly. A single marginally-positive horizon among several is noise, not an
    edge (the multiple-comparisons trap), so Scenario A requires BOTH a non-trivial
    **mean** skill (> ``edge_threshold``) AND positivity at (nearly) every horizon.
    Everything else — negative, or within the noise band — is Scenario B: do not
    build dynamic weighting on an unproven edge.

    Returns ``{scenario, aggregate_skill, n_positive, n_horizons, note}``.
    """
    vals = [s for s in pooled_skill_by_horizon.values() if s is not None]
    if not vals:
        return {"scenario": "B", "aggregate_skill": None, "n_positive": 0,
                "n_horizons": 0, "note": "no valid skill estimates"}
    agg = float(np.mean(vals))
    n_pos = sum(1 for s in vals if s > 0)
    consistent = n_pos >= max(2, len(vals) - 1)      # all, or all-but-one, positive
    if agg > edge_threshold and consistent:
        note = f"mean OOS skill {agg:+.3f} > {edge_threshold} and {n_pos}/{len(vals)} horizons positive"
        scenario = "A"
    elif agg <= 0:
        note = f"mean OOS skill {agg:+.3f} <= 0"
        scenario = "B"
    else:
        note = (f"mean OOS skill {agg:+.3f} within noise (< {edge_threshold}); "
                f"only {n_pos}/{len(vals)} horizons positive")
        scenario = "B"
    return {"scenario": scenario, "aggregate_skill": agg, "n_positive": n_pos,
            "n_horizons": len(vals), "note": note}
