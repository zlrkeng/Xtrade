"""Volatility / range forecasting (edge-hunt probe 3).

Pure: daily OHLC in -> out-of-sample forecast skill out. No IO.

Direction is near-random (every prior probe confirmed it), but **volatility
clusters** — calm follows calm, storms follow storms — and that is genuinely
forecastable. This grades whether next-day realized range can be predicted out of
sample, by an EWMA of recent ranges, against an honest climatology baseline
(predict the trailing mean range).

  skill_vs_climo = 1 - MSE(ewma) / MSE(climatology)   (> 0 ⇒ recent vol beats the
                                                        long-run mean — real skill)
  spearman       = rank corr of forecast vs realized range, out of sample
  hilo_hit       = accuracy of calling a high- vs low-range day (vs the train median)

A positive result reframes the copilot around what's actually predictable: range
expectations, sizing, "is this a chase", stop distance — not direction.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def true_range_pct(df):
    """Daily range as a fraction of close: (high - low) / close."""
    return ((df["high"] - df["low"]) / df["close"]).to_numpy(dtype=float)


def ewma_forecast(values, halflife):
    """One-step-ahead EWMA forecast: ``pred[t]`` uses only ``values[:t]`` (no
    lookahead). ``pred[0]`` is NaN."""
    alpha = 1.0 - 0.5 ** (1.0 / float(halflife))
    preds = np.full(len(values), np.nan)
    m = None
    for t, x in enumerate(values):
        if m is not None:
            preds[t] = m
        m = float(x) if m is None else alpha * float(x) + (1.0 - alpha) * m
    return preds


def expanding_mean_forecast(values):
    """Climatology: ``pred[t]`` = mean of ``values[:t]``. ``pred[0]`` NaN."""
    preds = np.full(len(values), np.nan)
    csum = 0.0
    for t, x in enumerate(values):
        if t > 0:
            preds[t] = csum / t
        csum += float(x)
    return preds


def _spearman(a, b):
    if len(a) < 5:
        return None
    ra, rb = pd.Series(a).rank().to_numpy(), pd.Series(b).rank().to_numpy()
    ra, rb = ra - ra.mean(), rb - rb.mean()
    denom = float(np.sqrt((ra * ra).sum() * (rb * rb).sum()))
    return float((ra * rb).sum() / denom) if denom > 0 else None


def grade_ranges(ranges, *, halflife=10, holdout=0.3, warmup=60):
    """Grade an EWMA range forecast on a chronological holdout. Returns
    ``{skill_vs_climo, spearman, hilo_hit, n_oos, halflife}``."""
    ranges = np.asarray(ranges, dtype=float)
    n = len(ranges)
    k = int(n * (1.0 - holdout))
    start = max(k, warmup)
    if n - start < 20:
        return {"skill_vs_climo": None, "spearman": None, "hilo_hit": None,
                "n_oos": 0, "halflife": halflife}

    pred = ewma_forecast(ranges, halflife)
    climo = expanding_mean_forecast(ranges)
    idx = np.arange(start, n)
    y, p, c = ranges[idx], pred[idx], climo[idx]
    ok = ~np.isnan(p) & ~np.isnan(c) & ~np.isnan(y)
    y, p, c = y[ok], p[ok], c[ok]
    if len(y) < 20:
        return {"skill_vs_climo": None, "spearman": None, "hilo_hit": None,
                "n_oos": int(len(y)), "halflife": halflife}

    mse_model = float(np.mean((p - y) ** 2))
    mse_climo = float(np.mean((c - y) ** 2))
    skill = float(1.0 - mse_model / mse_climo) if mse_climo > 0 else None

    thr = float(np.median(ranges[warmup:k])) if k > warmup else float(np.median(ranges[:k]))
    hilo = float(np.mean((p > thr) == (y > thr)))

    return {"skill_vs_climo": skill, "spearman": _spearman(p, y),
            "hilo_hit": hilo, "n_oos": int(len(y)), "halflife": halflife}


def grade_vol_forecast(df, *, halflife=10, holdout=0.3, warmup=60):
    """``grade_ranges`` over a daily OHLC DataFrame's realized range."""
    return grade_ranges(true_range_pct(df), halflife=halflife,
                        holdout=holdout, warmup=warmup)
