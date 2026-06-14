"""Quant team — probability ladders (level/step touch, matrix, live adjustment).

ATLAS vs Matrix boundary
------------------------
The functions in this module that operate on raw structural counting — in
particular :func:`calc_level_probs` and :func:`calc_step_probs` — are the
ATLAS price-structural primitives. **Do not modify their math.** The
golden-value tests pin them against the historical baseline.

The Matrix entry points (:func:`calc_matrix_probs`, :func:`calc_matrix_steps`)
are kept here for import compatibility but delegate to
:mod:`xtrade.quant.matrix`, where the adaptive (EWMA + Wilson CI)
implementation lives. The Matrix module does **not** import the ATLAS
primitives — touch counting is reimplemented there so changes to Matrix
cannot leak into ATLAS by construction.
"""
from __future__ import annotations

from typing import Optional

from xtrade.quant.indicators import calc_pivot
from xtrade.quant.matrix import (
    MatrixConfig,
    MatrixResult,
    calc_matrix_probs_full,
    calc_matrix_steps_full,
)


def find_cz(winter, threshold=6.0):
    """Find consolidation zones (clusters of D/W/M pivot levels within `threshold`)."""
    all_levels = []
    for tf_name, piv in winter.items():
        for lv, price in piv.items():
            all_levels.append({"tf": tf_name, "lv": lv, "price": price,
                               "label": f"{tf_name}({lv})"})
    cz_list = []; used = set()
    for i in range(len(all_levels)):
        if i in used: continue
        cluster = [all_levels[i]]
        for j in range(i + 1, len(all_levels)):
            if j in used: continue
            if abs(all_levels[i]["price"] - all_levels[j]["price"]) <= threshold:
                cluster.append(all_levels[j]); used.add(j)
        if len(cluster) >= 2:
            lo = min(x["price"] for x in cluster)
            hi = max(x["price"] for x in cluster)
            cz_list.append({"label": "+".join(x["label"] for x in cluster),
                            "low": lo, "high": hi, "dist": round(abs(hi - lo), 2)})
        used.add(i)
    cz_list.sort(key=lambda x: x["high"], reverse=True)
    return cz_list


def calc_prob_hl(df_daily, lookback=250, adr=None):
    if adr is None or adr == 0: return 50.0, 50.0, "B"
    recent = df_daily.tail(lookback + 1).reset_index(drop=True); cu = cd = 0
    for i in range(1, len(recent)):
        if recent.iloc[i]["high"] > recent.iloc[i - 1]["high"]: cu += 1
        if recent.iloc[i]["low"] < recent.iloc[i - 1]["low"]: cd += 1
    t = cu + cd if (cu + cd) > 0 else 1
    return round(cu / t * 100, 1), round(cd / t * 100, 1), "B" if cu >= cd else "S"


def calc_level_probs(df_daily, piv, mr_ms, lookback=250, adr_cv=1.0, adr_base=5):
    """Per-level touch probabilities. Returns (probs, raw_counts, eligible, total)."""
    recent = df_daily.tail(lookback + adr_base + 1).reset_index(drop=True)
    eligible = total = 0
    cnt = {k: 0 for k in ["pR1", "pR2", "pR3", "pS1", "pS2", "pS3",
                           "pMR1", "pMR2", "pMR3", "pMS1", "pMS2", "pMS3", "pPivot"]}
    n = len(recent); si = max(adr_base, n - lookback)
    for i in range(si, n):
        base = recent.iloc[i - 1]; curr = recent.iloc[i]; total += 1
        if adr_cv > 0:
            asl = recent.iloc[max(0, i - adr_base):i]
            if len(asl) >= 1:
                radr = (asl["high"] - asl["low"]).mean()
                if radr > 0 and (curr["high"] - curr["low"]) < adr_cv * radr: continue
        eligible += 1; p_row = calc_pivot(base)
        mr = {"MR1": (p_row["P"] + p_row["R1"]) / 2, "MR2": (p_row["R1"] + p_row["R2"]) / 2,
              "MR3": (p_row["R2"] + p_row["R3"]) / 2,
              "MS1": (p_row["S1"] + p_row["P"]) / 2, "MS2": (p_row["S2"] + p_row["S1"]) / 2,
              "MS3": (p_row["S3"] + p_row["S2"]) / 2}
        H = curr["high"]; L = curr["low"]
        if L <= p_row["P"] <= H: cnt["pPivot"] += 1
        for k, v in [("pR1", p_row["R1"]), ("pR2", p_row["R2"]), ("pR3", p_row["R3"])]:
            if H >= v: cnt[k] += 1
        for k, v in [("pS1", p_row["S1"]), ("pS2", p_row["S2"]), ("pS3", p_row["S3"])]:
            if L <= v: cnt[k] += 1
        for k, v in [("pMR1", mr["MR1"]), ("pMR2", mr["MR2"]), ("pMR3", mr["MR3"])]:
            if H >= v: cnt[k] += 1
        for k, v in [("pMS1", mr["MS1"]), ("pMS2", mr["MS2"]), ("pMS3", mr["MS3"])]:
            if L <= v: cnt[k] += 1
    if eligible == 0: return {k: 0 for k in cnt}, {k: 0 for k in cnt}, 0, 0
    probs = {k: int(round(v / eligible * 100)) for k, v in cnt.items()}
    return probs, cnt, eligible, total


def calc_prob_accuracy(probs, counts, eligible):
    """Calibration: winning side (UP vs DN) + threshold accuracy table."""
    if eligible == 0:
        return {"winner": "N/A", "analysis": [], "threshold_table": []}
    up_levels = [
        ("MR1", probs["pMR1"], counts["pMR1"]),
        ("R1", probs["pR1"], counts["pR1"]),
        ("MR2", probs["pMR2"], counts["pMR2"]),
        ("R2", probs["pR2"], counts["pR2"]),
        ("MR3", probs["pMR3"], counts["pMR3"]),
        ("R3", probs["pR3"], counts["pR3"]),
    ]
    dn_levels = [
        ("MS1", probs["pMS1"], counts["pMS1"]),
        ("S1", probs["pS1"], counts["pS1"]),
        ("MS2", probs["pMS2"], counts["pMS2"]),
        ("S2", probs["pS2"], counts["pS2"]),
        ("MS3", probs["pMS3"], counts["pMS3"]),
        ("S3", probs["pS3"], counts["pS3"]),
    ]
    avg_up = sum(x[1] for x in up_levels) / len(up_levels) if up_levels else 0
    avg_dn = sum(x[1] for x in dn_levels) / len(dn_levels) if dn_levels else 0
    winner = "UP" if avg_up > avg_dn else "DN" if avg_dn > avg_up else "EVEN"
    all_levels = up_levels + dn_levels
    thresholds = [
        (70, "≥70%", "สูงมาก — แตะได้เกือบทุกครั้ง"),
        (50, "≥50%", "สูง — แตะได้มากกว่าครึ่ง"),
        (35, "≥35%", "กลาง — แตะได้ 1 ใน 3"),
        (20, "≥20%", "ต่ำ — แตะได้ 1 ใน 5"),
        (10, "≥10%", "ต่ำมาก — แตะนานๆ ครั้ง"),
    ]
    threshold_table = []
    for thr, label, desc in thresholds:
        matching = [lv for lv in all_levels if lv[1] >= thr]
        up_match = [lv for lv in up_levels if lv[1] >= thr]
        dn_match = [lv for lv in dn_levels if lv[1] >= thr]
        total_hits = sum(lv[2] for lv in matching)
        total_possible = len(matching) * eligible if matching else 1
        actual_rate = round(total_hits / total_possible * 100, 1) if total_possible > 0 else 0
        threshold_table.append({
            "thr": thr, "label": label, "desc": desc,
            "levels_count": len(matching),
            "up_count": len(up_match),
            "dn_count": len(dn_match),
            "level_names": [lv[0] for lv in matching],
            "actual_rate": actual_rate, "total_hits": total_hits,
        })
    win_levels = up_levels if winner == "UP" else dn_levels
    win_analysis = []
    for name, pct, hit_count in win_levels:
        actual = round(hit_count / eligible * 100, 1) if eligible > 0 else 0
        win_analysis.append({"name": name, "prob": pct, "hits": hit_count, "of": eligible, "actual": actual})
    best_thr = max(threshold_table, key=lambda x: x["actual_rate"]) if threshold_table else None
    return {
        "winner": winner, "avg_up": round(avg_up, 1), "avg_dn": round(avg_dn, 1),
        "win_levels": win_analysis, "threshold_table": threshold_table,
        "best_threshold": best_thr, "eligible": eligible,
    }


def calc_step_probs(df_daily, piv, lookback=250, adr_cv=1.0, adr_base=5):
    hr1 = hr1r2 = hr2 = hr2r3 = hs1 = hs1s2 = hs2 = hs2s3 = 0
    hmr1 = hmr1mr2 = hmr2 = hmr2mr3 = hms1 = hms1ms2 = hms2 = hms2ms3 = 0
    recent = df_daily.tail(lookback + adr_base + 1).reset_index(drop=True)
    n = len(recent); si = max(adr_base, n - lookback)
    for i in range(si, n):
        base = recent.iloc[i - 1]; curr = recent.iloc[i]
        if adr_cv > 0:
            asl = recent.iloc[max(0, i - adr_base):i]
            if len(asl) >= 1:
                radr = (asl["high"] - asl["low"]).mean()
                if radr > 0 and (curr["high"] - curr["low"]) < adr_cv * radr: continue
        p_row = calc_pivot(base)
        mr = {"MR1": (p_row["P"] + p_row["R1"]) / 2, "MR2": (p_row["R1"] + p_row["R2"]) / 2,
              "MR3": (p_row["R2"] + p_row["R3"]) / 2,
              "MS1": (p_row["S1"] + p_row["P"]) / 2, "MS2": (p_row["S2"] + p_row["S1"]) / 2,
              "MS3": (p_row["S3"] + p_row["S2"]) / 2}
        H = curr["high"]; L = curr["low"]
        if H >= p_row["R1"]:
            hr1 += 1
            if H >= p_row["R2"]: hr1r2 += 1
        if H >= p_row["R2"]:
            hr2 += 1
            if H >= p_row["R3"]: hr2r3 += 1
        if L <= p_row["S1"]:
            hs1 += 1
            if L <= p_row["S2"]: hs1s2 += 1
        if L <= p_row["S2"]:
            hs2 += 1
            if L <= p_row["S3"]: hs2s3 += 1
        if H >= mr["MR1"]:
            hmr1 += 1
            if H >= mr["MR2"]: hmr1mr2 += 1
        if H >= mr["MR2"]:
            hmr2 += 1
            if H >= mr["MR3"]: hmr2mr3 += 1
        if L <= mr["MS1"]:
            hms1 += 1
            if L <= mr["MS2"]: hms1ms2 += 1
        if L <= mr["MS2"]:
            hms2 += 1
            if L <= mr["MS3"]: hms2ms3 += 1

    def sp(n_, d):
        return round(n_ / d * 100, 1) if d > 0 else 0.0

    return {
        "up_r1r2": sp(hr1r2, hr1), "base_r1r2": hr1, "up_r2r3": sp(hr2r3, hr2), "base_r2r3": hr2,
        "dn_s1s2": sp(hs1s2, hs1), "base_s1s2": hs1, "dn_s2s3": sp(hs2s3, hs2), "base_s2s3": hs2,
        "up_mr1mr2": sp(hmr1mr2, hmr1), "base_mr1mr2": hmr1,
        "up_mr2mr3": sp(hmr2mr3, hmr2), "base_mr2mr3": hmr2,
        "dn_ms1ms2": sp(hms1ms2, hms1), "base_ms1ms2": hms1,
        "dn_ms2ms3": sp(hms2ms3, hms2), "base_ms2ms3": hms2,
    }


def calc_step_from_touch_probs(probs):
    def cond(pb, pa):
        return round((pb / 100) / (pa / 100) * 100, 1) if pa > 0 else 0.0
    return {
        "up_r1r2": cond(probs["pR2"], probs["pR1"]),
        "up_r2r3": cond(probs["pR3"], probs["pR2"]),
        "up_mr1mr2": cond(probs["pMR2"], probs["pMR1"]),
        "up_mr2mr3": cond(probs["pMR3"], probs["pMR2"]),
        "dn_s1s2": cond(probs["pS2"], probs["pS1"]),
        "dn_s2s3": cond(probs["pS3"], probs["pS2"]),
        "dn_ms1ms2": cond(probs["pMS2"], probs["pMS1"]),
        "dn_ms2ms3": cond(probs["pMS3"], probs["pMS2"]),
    }


def calc_matrix_probs(df_daily, piv=None, mr_ms=None, lookback=250,
                      vol_regime: Optional[str] = None,
                      config: Optional[MatrixConfig] = None):
    """Adaptive Matrix touch probabilities.

    Returns the legacy ``(probs, counts, eligible, total)`` 4-tuple. The
    int values in ``probs`` are now Wilson lower bounds of EWMA-weighted
    estimates, and ``eligible`` is the Kish effective sample size (rounded).

    Implementation lives in :mod:`xtrade.quant.matrix` — decoupled from
    ATLAS by design. Optional ``vol_regime`` (LOW / NORMAL / HIGH / EXTREME)
    shortens or lengthens EWMA memory; ``None`` → NORMAL. ``config`` lets
    the caller override the default half-life / z / regime multipliers.

    Use :func:`xtrade.quant.matrix.calc_matrix_probs_full` for the full
    payload (point estimate, CI bounds, α, regime).
    """
    r = calc_matrix_probs_full(df_daily, piv, mr_ms, lookback, vol_regime, config)
    return r.probs, r.counts, r.eligible, r.total


def calc_matrix_steps(df_daily, piv=None, lookback=250,
                      vol_regime: Optional[str] = None,
                      config: Optional[MatrixConfig] = None):
    """Adaptive conditional-step Matrix.

    Returns the legacy ``up_*`` / ``dn_*`` / ``base_*`` dict shape with
    Wilson-lower-bound percentages. For the per-step CI payload, call
    :func:`xtrade.quant.matrix.calc_matrix_steps_full` directly.
    """
    full = calc_matrix_steps_full(df_daily, piv, lookback, vol_regime, config)
    return {k: v for k, v in full.items() if not k.startswith("_")}


def calc_step_count(curr_price, d_piv, mr_ms, yest_close):
    """Count of pivot levels crossed from yesterday's close."""
    up_levels = sorted([d_piv["P"], mr_ms["MR1"], d_piv["R1"], mr_ms["MR2"],
                        d_piv["R2"], mr_ms["MR3"], d_piv["R3"]])
    dn_levels = sorted([d_piv["P"], mr_ms["MS1"], d_piv["S1"], mr_ms["MS2"],
                        d_piv["S2"], mr_ms["MS3"], d_piv["S3"]], reverse=True)
    u_step = sum(1 for lv in up_levels if curr_price >= lv > yest_close)
    d_step = sum(1 for lv in dn_levels if curr_price <= lv < yest_close)
    return u_step, d_step


def calc_nearest_pivot(curr_price, d_piv, mr_ms):
    all_levels = {}
    all_levels.update(d_piv)
    all_levels.update(mr_ms)
    nearest_name = "P"
    nearest_dist = abs(curr_price - d_piv["P"])
    for name, price in all_levels.items():
        dist = abs(curr_price - price)
        if dist < nearest_dist:
            nearest_dist = dist
            nearest_name = name
    return nearest_name, round(nearest_dist, 2)


def calc_live_probs(curr_price, d_piv, mr_ms, probs, adr):
    """LIVE probability adjusted for intraday position (proximity bonus)."""
    def adj(base_pct, level_price, is_up=True):
        if adr <= 0: return base_pct
        dist = abs(curr_price - level_price)
        ratio = dist / adr
        if is_up and curr_price > level_price:
            return min(99, base_pct + (1 - min(ratio, 1)) * 15)
        elif not is_up and curr_price < level_price:
            return min(99, base_pct + (1 - min(ratio, 1)) * 15)
        elif is_up and curr_price <= level_price:
            return max(1, base_pct * (1 - ratio * 0.3))
        else:
            return max(1, base_pct * (1 - ratio * 0.3))
    return {
        "R1": round(adj(probs.get("pR1", 0), d_piv["R1"], True), 1),
        "R2": round(adj(probs.get("pR2", 0), d_piv["R2"], True), 1),
        "R3": round(adj(probs.get("pR3", 0), d_piv["R3"], True), 1),
        "MR1": round(adj(probs.get("pMR1", 0), mr_ms.get("MR1", d_piv["R1"]), True), 1),
        "MR2": round(adj(probs.get("pMR2", 0), mr_ms.get("MR2", d_piv["R2"]), True), 1),
        "MR3": round(adj(probs.get("pMR3", 0), mr_ms.get("MR3", d_piv["R3"]), True), 1),
        "S1": round(adj(probs.get("pS1", 0), d_piv["S1"], False), 1),
        "S2": round(adj(probs.get("pS2", 0), d_piv["S2"], False), 1),
        "S3": round(adj(probs.get("pS3", 0), d_piv["S3"], False), 1),
        "MS1": round(adj(probs.get("pMS1", 0), mr_ms.get("MS1", d_piv["S1"]), False), 1),
        "MS2": round(adj(probs.get("pMS2", 0), mr_ms.get("MS2", d_piv["S2"]), False), 1),
        "MS3": round(adj(probs.get("pMS3", 0), mr_ms.get("MS3", d_piv["S3"]), False), 1),
    }
