"""Verdict ablation study (Scenario B path).

Pure: replay records (each carrying the per-tool scorecard, via
``replay_verdicts(..., record_tools=True)``) in → per-tool diagnostics out. The
baseline showed the composite verdict has no out-of-sample edge and abstains
~95% of the time; this module locates *which* of the ~16 tools are responsible,
so noise-adders can be stripped before any dynamic re-weighting.

Four read-outs, every skill number out-of-sample (it reuses
``verdict_calibration.walk_forward``, so it is directly comparable to the
baseline):

  * **standalone_skill** — each tool's own ``bull_pct`` as a mini-score
    (``(bull_pct-50)*2``) graded against the forward return. Which tools carry
    individual predictive signal?
  * **leave_one_out** — recompute ``weighted_bull`` with each tool removed (cheap,
    from the recorded scorecard — no verdict re-run) and grade the resulting
    composite. A tool whose removal *raises* skill is a net negative to strip.
  * **correlations** — pairwise correlation of the tools' ``bull_pct`` series;
    flags redundant pairs (the de-correlation the owner asked for).
  * **abstention** — how compressed the composite is and how often each tool is
    actually off-neutral; explains the ~95% WAIT.
"""
from __future__ import annotations

import numpy as np

from xtrade.quant.verdict_calibration import walk_forward


def _weighted_bull(tools):
    tw = sum(t["weight"] for t in tools) or 1.0
    return sum(t["bull_pct"] * t["weight"] for t in tools) / tw


def _bp(tools, name, default=50.0):
    for t in tools:
        if t["name"] == name:
            return t["bull_pct"]
    return default


def _recs(scores, fwd):
    return [{"score": float(s), "fwd_return": float(f)} for s, f in zip(scores, fwd)]


def tool_names(records):
    """Tool names in scorecard order (assumed stable across bars)."""
    return [t["name"] for t in records[0]["tools"]]


def standalone_skill(records, *, n_folds=5):
    """Each tool's own out-of-sample pooled Brier skill, as a solo predictor."""
    names = tool_names(records)
    fwd = [r["fwd_return"] for r in records]
    out = {}
    for nm in names:
        scores = [(_bp(r["tools"], nm) - 50.0) * 2.0 for r in records]
        out[nm] = walk_forward(_recs(scores, fwd), n_folds=n_folds)["pooled_skill"]
    return out


def leave_one_out(records, *, n_folds=5):
    """Composite proxy skill with the full toolset and with each tool removed.

    The composite proxy is ``(weighted_bull - 50) * 2`` (the tool-driven core of
    the score, before context multipliers — which are ~neutral in the replay and
    only scale a near-zero score). ``delta = loo_skill - full_skill``: positive ⇒
    removing the tool *helps* (a noise-adder)."""
    names = tool_names(records)
    fwd = [r["fwd_return"] for r in records]
    full = walk_forward(_recs([(_weighted_bull(r["tools"]) - 50.0) * 2.0 for r in records],
                              fwd), n_folds=n_folds)["pooled_skill"]
    per = {}
    for nm in names:
        scores = [(_weighted_bull([t for t in r["tools"] if t["name"] != nm]) - 50.0) * 2.0
                  for r in records]
        loo = walk_forward(_recs(scores, fwd), n_folds=n_folds)["pooled_skill"]
        per[nm] = {"loo_skill": loo,
                   "delta": (loo - full) if (loo is not None and full is not None) else None}
    return {"full_proxy_skill": full, "per_tool": per}


def correlations(records, *, threshold=0.8):
    """Pairwise Pearson correlation of the tools' bull_pct series + redundant
    pairs (|r| >= threshold) — the de-correlation read."""
    names = tool_names(records)
    mat = np.array([[_bp(r["tools"], nm) for nm in names] for r in records], dtype=float)
    n = len(names)
    redundant = []
    for a in range(n):
        for b in range(a + 1, n):
            xa, xb = mat[:, a], mat[:, b]
            if xa.std() > 1e-9 and xb.std() > 1e-9:
                r = float(np.corrcoef(xa, xb)[0, 1])
                if abs(r) >= threshold:
                    redundant.append([names[a], names[b], round(r, 2)])
    return {"names": names, "redundant_pairs": redundant}


def abstention(records):
    """Why the verdict is mostly WAIT: composite-proxy compression + per-tool
    activity (how often each tool is off-neutral)."""
    names = tool_names(records)
    comp = np.array([(_weighted_bull(r["tools"]) - 50.0) * 2.0 for r in records])
    weights = {t["name"]: t["weight"] for t in records[0]["tools"]}
    activity = {}
    for nm in names:
        bps = np.array([_bp(r["tools"], nm) for r in records])
        activity[nm] = {
            "weight": weights.get(nm, 0),
            "mean_bull_pct": round(float(bps.mean()), 1),
            "std": round(float(bps.std()), 1),
            "pct_active": round(100.0 * float(np.mean(np.abs(bps - 50.0) >= 10.0)), 1),
        }
    return {
        "pct_proxy_within_10": round(100.0 * float(np.mean(np.abs(comp) < 10.0)), 1),
        "mean_abs_proxy": round(float(np.abs(comp).mean()), 2),
        "tool_activity": activity,
    }


def run_ablation(records, *, n_folds=5, redundancy_threshold=0.8):
    """Full ablation read-out. ``records`` must carry the per-tool ``tools`` list
    (replay with ``record_tools=True``)."""
    if not records or "tools" not in records[0]:
        raise ValueError("records must include per-tool scores (record_tools=True)")
    return {
        "n": len(records),
        "tools": tool_names(records),
        "standalone_skill": standalone_skill(records, n_folds=n_folds),
        "leave_one_out": leave_one_out(records, n_folds=n_folds),
        "correlations": correlations(records, threshold=redundancy_threshold),
        "abstention": abstention(records),
    }
