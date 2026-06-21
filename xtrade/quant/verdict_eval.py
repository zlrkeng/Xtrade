"""Verdict evaluation harness (Phase 1 — measure the composite SG verdict).

Pure: DataFrames in → metrics out. No IO, no ``data_source``, no broker.

The Signal Intelligence verdict (``compose_signal_from_frames`` → a ``score`` in
[-100, 100] plus a 7-way ``signal`` label) is the dashboard's flagship analytic,
yet its *predictive accuracy* has never been measured — the existing backtest
grades a mean-reversion price strategy, not the verdict itself. This harness
closes that loop so the verdict can be sharpened against evidence instead of
asserted.

``replay_verdicts`` walks an intraday series bar by bar with **no lookahead**
(every frame is sliced to bars at-or-before the evaluation bar; the daily frame
additionally drops the still-forming day, mirroring the live adapter), recomputes
the verdict as-of that bar, and pairs it with the realized forward return over a
fixed horizon. ``evaluate`` turns those (score, forward-return) pairs into:

  * per-direction hit-rate + expectancy — is a bullish verdict followed by an up
    move more often than not, and by how much on average?
  * a score→outcome **calibration table** — does a +70 score actually win ~70%?
  * a Spearman rank correlation between score and forward return — one number for
    "is the score monotonically predictive?"

News + session are held at a neutral, fixed context (CLEAR / active) so the
harness isolates the *technical* verdict edge; the live news/session gating is a
separate wall-clock modifier inside ``ai_decision_engine`` and is evaluated apart
from the signal's directional skill.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from xtrade.quant.signal_engine import compose_signal_from_frames, _ensure_tick_volume

# Neutral context — isolates the technical edge from live news/session gating.
_NEUTRAL_NEWS = ("CLEAR", "", "")
_NEUTRAL_SESSION = ("NY", True, False)

# Calibration bands, aligned with ai_decision_engine's action thresholds.
_SCORE_BINS = [-100, -60, -30, -10, 10, 30, 60, 100]
_BAND_LABELS = ["STRONG SELL", "SELL", "LEAN SELL", "WAIT",
                "LEAN BUY", "BUY", "STRONG BUY"]


# ── frame slicing (no lookahead) ─────────────────────────────────────────────

def _as_of(frame, t):
    """Rows of ``frame`` with ``time <= t``. None passes through (optional TF)."""
    if frame is None or len(frame) == 0:
        return None
    return frame.loc[frame["time"] <= t]


def _daily_completed(df_d, t):
    """Completed daily bars strictly before ``t``'s calendar day — the live
    adapter excludes the forming day, so the as-of daily must too."""
    if df_d is None or len(df_d) == 0:
        return None
    day = pd.Timestamp(t).normalize()
    return df_d.loc[df_d["time"].dt.normalize() < day]


# ── replay ───────────────────────────────────────────────────────────────────

def replay_verdicts(symbol, timeframe, df, df_d, df_h4=None, df_h1=None, df_w=None,
                    *, horizon=4, stride=1, min_bars=60, min_daily=120,
                    max_points=None, extra_horizons=(), record_tools=False,
                    news=_NEUTRAL_NEWS, session=_NEUTRAL_SESSION):
    """Replay the verdict across ``df`` and pair each with its forward return.

    Returns a list of ``{time, score, signal, entry, fwd_return}`` records, one
    per evaluated bar. Bars without enough as-of history, or for which the verdict
    raises, are skipped (the harness is robust to thin slices the way the live
    adapter is). ``horizon`` is measured in ``df`` bars; ``stride`` subsamples the
    series; ``max_points`` caps the count (keeps offline runs fast).

    ``extra_horizons`` (e.g. ``(1, 3)``) records the forward return at several
    horizons in one verdict pass — each record gains ``fwd_returns: {h: ret}`` —
    so the verdict (the expensive part) is computed once and graded at multiple
    look-aheads. ``fwd_return`` always carries the primary ``horizon``.
    """
    df = df.reset_index(drop=True).copy()
    _ensure_tick_volume(df)
    df_d = df_d.copy()
    _ensure_tick_volume(df_d)
    for f in (df_h4, df_h1, df_w):
        if f is not None:
            _ensure_tick_volume(f)

    horizons = tuple(sorted(set((int(horizon),) + tuple(int(h) for h in extra_horizons))))
    max_h = max(horizons)

    times = df["time"]
    closes = df["close"].to_numpy(dtype=float)
    n = len(df)
    records = []

    for i in range(0, n - max_h, max(1, stride)):
        if i + 1 < min_bars:
            continue
        t = times.iloc[i]
        df_i = df.iloc[: i + 1]
        df_d_i = _daily_completed(df_d, t)
        if df_d_i is None or len(df_d_i) < min_daily:
            continue
        df_h4_i = _as_of(df_h4, t)
        df_h1_i = _as_of(df_h1, t)
        df_w_i = _as_of(df_w, t)

        try:
            verdict = compose_signal_from_frames(
                symbol, timeframe, df_i, df_d_i, df_h4_i, df_h1_i, df_w_i,
                news, session, corr=None)
            score = float(verdict["score"])
            label = verdict["signal"]
        except Exception:
            continue

        entry = closes[i]
        if not (entry and math.isfinite(entry)):
            continue
        fwd = (closes[i + horizon] - entry) / entry
        if not math.isfinite(fwd):
            continue
        rec = {"time": int(pd.Timestamp(t).timestamp()), "score": score,
               "signal": label, "entry": entry, "fwd_return": fwd}
        if extra_horizons:
            rec["fwd_returns"] = {h: float((closes[i + h] - entry) / entry)
                                  for h in horizons}
        if record_tools:
            rec["tools"] = [{"name": tl["name"],
                             "bull_pct": float(tl.get("bull_pct", 50)),
                             "weight": float(tl.get("weight", 0))}
                            for tl in verdict.get("tools", [])]
        records.append(rec)
        if max_points and len(records) >= max_points:
            break

    return records


# ── aggregation ──────────────────────────────────────────────────────────────

def _spearman(a, b):
    """Spearman rank correlation, scipy-free. None if < 3 points or degenerate."""
    if len(a) < 3:
        return None
    ra = pd.Series(a).rank().to_numpy()
    rb = pd.Series(b).rank().to_numpy()
    ra = ra - ra.mean()
    rb = rb - rb.mean()
    denom = math.sqrt(float((ra * ra).sum()) * float((rb * rb).sum()))
    if denom == 0:
        return None
    return float((ra * rb).sum() / denom)


def _direction_stats(fwd, kind):
    """Hit-rate + expectancy for a slice of forward returns. ``kind`` decides what
    counts as a 'win': bull → up move, bear → down move."""
    m = np.asarray(fwd, dtype=float)
    if m.size == 0:
        return {"n": 0, "mean_fwd": None, "win_rate": None, "expectancy": None}
    if kind == "bull":
        wins = (m > 0)
    elif kind == "bear":
        wins = (m < 0)
    else:
        wins = None
    # Expectancy in directional return units: +fwd for bull, -fwd for bear.
    edge = m if kind == "bull" else -m if kind == "bear" else m
    return {
        "n": int(m.size),
        "mean_fwd": float(m.mean()),
        "win_rate": (float(wins.mean()) if wins is not None else None),
        "expectancy": float(edge.mean()),
    }


def evaluate(records, *, bull_thresh=10, bear_thresh=-10):
    """Aggregate replay records into predictive-accuracy + calibration metrics."""
    if not records:
        return {"n": 0, "bull": _direction_stats([], "bull"),
                "bear": _direction_stats([], "bear"),
                "neutral": _direction_stats([], "neutral"),
                "directional_edge": None, "spearman_score_vs_fwd": None,
                "mean_fwd_all": None, "calibration": []}

    scores = np.array([r["score"] for r in records], dtype=float)
    fwd = np.array([r["fwd_return"] for r in records], dtype=float)

    bull = scores >= bull_thresh
    bear = scores <= bear_thresh
    neutral = ~bull & ~bear

    edge = (float(fwd[bull].mean() - fwd[bear].mean())
            if bull.any() and bear.any() else None)

    cats = pd.cut(pd.Series(scores), bins=_SCORE_BINS, labels=_BAND_LABELS,
                  include_lowest=True)
    calibration = []
    for label in _BAND_LABELS:
        m = fwd[(cats == label).to_numpy()]
        calibration.append({
            "band": label,
            "n": int(m.size),
            "mean_fwd": (float(m.mean()) if m.size else None),
            "win_rate": (float((m > 0).mean()) if m.size else None),
        })

    return {
        "n": len(records),
        "bull": _direction_stats(fwd[bull], "bull"),
        "bear": _direction_stats(fwd[bear], "bear"),
        "neutral": _direction_stats(fwd[neutral], "neutral"),
        "directional_edge": edge,
        "spearman_score_vs_fwd": _spearman(scores, fwd),
        "mean_fwd_all": float(fwd.mean()),
        "calibration": calibration,
    }


def run(symbol, timeframe, df, df_d, df_h4=None, df_h1=None, df_w=None, *,
        horizon=4, stride=1, min_bars=60, min_daily=120, max_points=None,
        bull_thresh=10, bear_thresh=-10):
    """Convenience: ``replay_verdicts`` then ``evaluate``. Returns
    ``{records, metrics}``."""
    records = replay_verdicts(
        symbol, timeframe, df, df_d, df_h4, df_h1, df_w,
        horizon=horizon, stride=stride, min_bars=min_bars, min_daily=min_daily,
        max_points=max_points)
    return {"records": records,
            "metrics": evaluate(records, bull_thresh=bull_thresh,
                                bear_thresh=bear_thresh)}
