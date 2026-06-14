"""Quant team — Smart Money Concepts + Fibonacci structure.

Contains: fractal swing detection, impulse moves, Fib zones/extensions/touch,
multi-structure unified Fib table, BOS/CHoCH market structure, multi-TF trend.
"""
from __future__ import annotations

import pandas as pd

from xtrade.engineering.mt5_client import TF_MAP, get_ohlcv


# Fibonacci constants
FIB_RETRACE = [0.236, 0.382, 0.500, 0.618, 0.705, 0.786]
FIB_EXTENSIONS = [1.000, 1.272, 1.618, 2.618]
GOLDEN_ZONE = (0.500, 0.705)  # institutional accumulation zone
DEEP_ZONE = (0.705, 0.786)    # sniper entry zone


def find_structure_swings(df, lookback, fractal_n=5):
    """Fractal swing detection (body-based, filters wicks). Returns (highs, lows, dir, swing_h, swing_l)."""
    recent = df.tail(lookback).reset_index(drop=True)
    if len(recent) < fractal_n * 3:
        return [], [], "N/A", None, None

    f_highs = []
    f_lows = []

    for i in range(fractal_n, len(recent) - fractal_n):
        window = recent.iloc[i - fractal_n:i + fractal_n + 1]
        if recent["high"].iloc[i] == window["high"].max():
            body_top = max(recent["open"].iloc[i], recent["close"].iloc[i])
            wick_ratio = (recent["high"].iloc[i] - body_top) / max(
                recent["high"].iloc[i] - recent["low"].iloc[i], 0.01)
            f_highs.append({
                "idx": i, "price": recent["high"].iloc[i],
                "body_price": body_top, "wick_ratio": round(wick_ratio, 3),
                "time": recent["time"].iloc[i] if "time" in recent.columns else None,
            })
        if recent["low"].iloc[i] == window["low"].min():
            body_bot = min(recent["open"].iloc[i], recent["close"].iloc[i])
            wick_ratio = (body_bot - recent["low"].iloc[i]) / max(
                recent["high"].iloc[i] - recent["low"].iloc[i], 0.01)
            f_lows.append({
                "idx": i, "price": recent["low"].iloc[i],
                "body_price": body_bot, "wick_ratio": round(wick_ratio, 3),
                "time": recent["time"].iloc[i] if "time" in recent.columns else None,
            })

    if not f_highs or not f_lows:
        hi_idx = recent["high"].idxmax()
        lo_idx = recent["low"].idxmin()
        sh = recent["high"].iloc[hi_idx]
        sl_v = recent["low"].iloc[lo_idx]
        d = "UP" if lo_idx < hi_idx else "DOWN"
        return f_highs, f_lows, d, sh, sl_v

    for i in range(1, len(f_highs)):
        f_highs[i]["label"] = "HH" if f_highs[i]["price"] > f_highs[i - 1]["price"] else "LH"
    if f_highs: f_highs[0]["label"] = "H"

    for i in range(1, len(f_lows)):
        f_lows[i]["label"] = "HL" if f_lows[i]["price"] > f_lows[i - 1]["price"] else "LL"
    if f_lows: f_lows[0]["label"] = "L"

    best_high = max(f_highs, key=lambda x: x["price"])
    best_low = min(f_lows, key=lambda x: x["price"])
    direction = "UP" if best_low["idx"] < best_high["idx"] else "DOWN"
    return f_highs, f_lows, direction, best_high["price"], best_low["price"]


def find_impulse_move(swings_h, swings_l, direction, min_swings=2):
    """BOS-validated impulse move. Returns (high, low, is_valid)."""
    if len(swings_h) < 2 or len(swings_l) < 2:
        if swings_h and swings_l:
            return max(s["price"] for s in swings_h), min(s["price"] for s in swings_l), False
        return None, None, False

    if direction == "UP":
        hh_list = [s for s in swings_h if s.get("label") in ["HH", "H"]]
        hl_list = [s for s in swings_l if s.get("label") in ["HL", "L"]]
        if hh_list and hl_list:
            impulse_high = hh_list[-1]["price"]
            valid_lows = [s for s in hl_list if s["idx"] < hh_list[-1]["idx"]]
            if valid_lows:
                impulse_low = valid_lows[-1]["price"]
                return impulse_high, impulse_low, True
        return max(s["price"] for s in swings_h), min(s["price"] for s in swings_l[-3:]), False
    else:
        ll_list = [s for s in swings_l if s.get("label") in ["LL", "L"]]
        lh_list = [s for s in swings_h if s.get("label") in ["LH", "H"]]
        if ll_list and lh_list:
            impulse_low = ll_list[-1]["price"]
            valid_highs = [s for s in lh_list if s["idx"] < ll_list[-1]["idx"]]
            if valid_highs:
                impulse_high = valid_highs[-1]["price"]
                return impulse_high, impulse_low, True
        return max(s["price"] for s in swings_h[-3:]), min(s["price"] for s in swings_l), False


def calc_fib_zones(swing_high, swing_low, direction):
    """Fibonacci zones (not lines). Returns (retrace_zones, extension_zones)."""
    if swing_high is None or swing_low is None: return [], []
    rng = swing_high - swing_low
    if rng <= 0: return [], []

    zone_width = rng * 0.015

    retrace_zones = []
    for r in FIB_RETRACE:
        if direction == "UP":
            price = round(swing_high - rng * r, 2)
        else:
            price = round(swing_low + rng * r, 2)
        zone_h = round(price + zone_width, 2)
        zone_l = round(price - zone_width, 2)
        if GOLDEN_ZONE[0] <= r <= GOLDEN_ZONE[1]:
            zone_name = "GOLDEN"
        elif DEEP_ZONE[0] <= r <= DEEP_ZONE[1]:
            zone_name = "DEEP"
        elif r <= 0.382:
            zone_name = "SHALLOW"
        else:
            zone_name = "STANDARD"
        retrace_zones.append({
            "ratio": r, "label": format(r * 100, ".1f") + "%",
            "price": price, "zone_high": zone_h, "zone_low": zone_l,
            "zone_name": zone_name, "type": "Retrace",
        })

    ext_zones = []
    for r in FIB_EXTENSIONS:
        if direction == "UP":
            price = round(swing_low + rng * r, 2)
        else:
            price = round(swing_high - rng * r, 2)
        ext_zones.append({
            "ratio": r, "label": format(r * 100, ".1f") + "%",
            "price": price, "zone_high": round(price + zone_width, 2),
            "zone_low": round(price - zone_width, 2),
            "zone_name": "EXTENSION", "type": "Extend",
        })

    return retrace_zones, ext_zones


def calc_fib_touch_prob(df_daily, zones, direction, swing_high, swing_low,
                        lookback=250, adr_cv=1.0, adr_base=5):
    """Touch probability for each Fib zone."""
    if not zones: return {}
    recent = df_daily.tail(lookback + adr_base + 1).reset_index(drop=True)
    n = len(recent)
    si = max(adr_base, n - lookback)
    cnt = {z["label"]: 0 for z in zones}
    eligible = 0
    for i in range(si, n):
        curr = recent.iloc[i]
        if adr_cv > 0:
            asl = recent.iloc[max(0, i - adr_base):i]
            if len(asl) >= 1:
                radr = (asl["high"] - asl["low"]).mean()
                if radr > 0 and (curr["high"] - curr["low"]) < adr_cv * radr:
                    continue
        eligible += 1
        H = curr["high"]; L = curr["low"]
        for z in zones:
            if L <= z["zone_high"] and H >= z["zone_low"]:
                cnt[z["label"]] += 1
    if eligible == 0: return {z["label"]: 0 for z in zones}
    return {k: int(round(v / eligible * 100)) for k, v in cnt.items()}


def build_stable_fib_table(df_d, df_w, df_d_prob, d_piv, mr_ms,
                           lookback=250, adr_cv=1.0, adr_base=5, cz_thr=6.0):
    """Multi-Structure Fibonacci (Major/Inter/Minor + W1) with confluence stars."""
    mj_sh, mj_sl, mj_dir, mj_high, mj_low = find_structure_swings(df_d, lookback=200, fractal_n=7)
    mj_imp_h, mj_imp_l, mj_valid = find_impulse_move(mj_sh, mj_sl, mj_dir)
    mj_ret, mj_ext = calc_fib_zones(mj_imp_h, mj_imp_l, mj_dir)

    it_sh, it_sl, it_dir, it_high, it_low = find_structure_swings(df_d, lookback=80, fractal_n=5)
    it_imp_h, it_imp_l, it_valid = find_impulse_move(it_sh, it_sl, it_dir)
    it_ret, it_ext = calc_fib_zones(it_imp_h, it_imp_l, it_dir)

    mn_sh, mn_sl, mn_dir, mn_high, mn_low = find_structure_swings(df_d, lookback=30, fractal_n=3)
    mn_imp_h, mn_imp_l, mn_valid = find_impulse_move(mn_sh, mn_sl, mn_dir)
    mn_ret, mn_ext = calc_fib_zones(mn_imp_h, mn_imp_l, mn_dir)

    w1_sh, w1_sl, w1_dir, w1_high, w1_low = (
        find_structure_swings(df_w, lookback=30, fractal_n=3)
        if df_w is not None and len(df_w) >= 15 else ([], [], "N/A", None, None)
    )
    w1_imp_h, w1_imp_l, w1_valid = (
        find_impulse_move(w1_sh, w1_sl, w1_dir) if w1_high else (None, None, False)
    )
    w1_ret, w1_ext = calc_fib_zones(w1_imp_h, w1_imp_l, w1_dir)

    all_zones = mj_ret + it_ret + mn_ret
    probs = (calc_fib_touch_prob(df_d_prob, all_zones, mj_dir, mj_high, mj_low,
                                  lookback, adr_cv, adr_base) if mj_high else {})

    pivot_levels = {}
    pivot_levels.update(d_piv)
    pivot_levels.update(mr_ms)

    unified = []

    def register_zones(zones, struct_name, valid_impulse):
        for z in zones:
            z["struct"] = struct_name
            z["impulse_valid"] = valid_impulse
            z["prob"] = probs.get(z["label"], 0)
            z["piv_match"] = None
            for pk, pv in pivot_levels.items():
                if z["zone_low"] - cz_thr <= pv <= z["zone_high"] + cz_thr:
                    z["piv_match"] = pk
                    break
            unified.append(z)

    register_zones(mj_ret, "MAJOR", mj_valid)
    register_zones(it_ret, "INTER", it_valid)
    register_zones(mn_ret, "MINOR", mn_valid)
    register_zones(w1_ret, "W1", w1_valid)
    register_zones(mj_ext, "MAJOR", mj_valid)
    register_zones(it_ext, "INTER", it_valid)

    merged = []
    used = set()

    for i, lv in enumerate(unified):
        if i in used: continue
        cluster = [lv]
        sources = {lv["struct"]}
        for j, lv2 in enumerate(unified):
            if j <= i or j in used: continue
            if abs(lv["price"] - lv2["price"]) <= cz_thr:
                cluster.append(lv2)
                sources.add(lv2["struct"])
                used.add(j)
        used.add(i)

        stars = len(sources)
        if lv.get("piv_match"): stars += 1
        if lv.get("zone_name") == "GOLDEN": stars += 1
        if lv.get("impulse_valid"): stars = min(stars + 1, 6)
        stars = min(stars, 5)

        avg_price = round(sum(c["price"] for c in cluster) / len(cluster), 2)
        best_prob = max(c.get("prob", 0) for c in cluster)
        zone_w = max(c["zone_high"] for c in cluster) - min(c["zone_low"] for c in cluster)

        merged.append({
            "label": lv["label"], "ratio": lv["ratio"], "price": avg_price,
            "type": lv["type"], "prob": best_prob,
            "zone_name": lv.get("zone_name", ""),
            "zone_high": round(avg_price + zone_w / 2, 2),
            "zone_low": round(avg_price - zone_w / 2, 2),
            "sources": sorted(sources), "stars": stars,
            "piv_match": lv.get("piv_match"),
            "impulse_valid": any(c.get("impulse_valid") for c in cluster),
            "struct_count": len(sources),
        })

    merged.sort(key=lambda x: (-x["stars"], -x["prob"]))

    swing_info = {
        "d1": {"high": mj_high, "low": mj_low, "dir": mj_dir},
        "w1": {"high": w1_high, "low": w1_low, "dir": w1_dir},
        "structures": {
            "major": {"high": mj_imp_h, "low": mj_imp_l, "dir": mj_dir, "valid": mj_valid, "bars": 200},
            "inter": {"high": it_imp_h, "low": it_imp_l, "dir": it_dir, "valid": it_valid, "bars": 80},
            "minor": {"high": mn_imp_h, "low": mn_imp_l, "dir": mn_dir, "valid": mn_valid, "bars": 30},
        },
        "trend_align": mj_dir == it_dir == mn_dir,
    }

    return merged, swing_info


def detect_trend(df, n=20):
    """Legacy wrapper — calls detect_market_structure and returns simple (trend, pattern)."""
    ms = detect_market_structure(df, n)
    return ms["trend"], ms["pattern"]


def detect_market_structure(df, n=20):
    """Full Market Structure: trend, pattern, BOS, CHoCH, phase, strength."""
    lookback = min(n * 5, len(df))
    recent = df.tail(lookback).reset_index(drop=True)

    highs = []
    lows = []
    for i in range(n, len(recent) - n):
        wh = recent["high"].iloc[i - n:i + n + 1].values
        if recent["high"].iloc[i] == max(wh):
            highs.append({"idx": i, "price": recent["high"].iloc[i],
                          "time": recent["time"].iloc[i] if "time" in recent.columns else None})
        wl = recent["low"].iloc[i - n:i + n + 1].values
        if recent["low"].iloc[i] == min(wl):
            lows.append({"idx": i, "price": recent["low"].iloc[i],
                          "time": recent["time"].iloc[i] if "time" in recent.columns else None})

    result = {
        "trend": "NEUTRAL", "pattern": "N/A",
        "swing_highs": highs, "swing_lows": lows,
        "swing_map": [], "bos_count": 0, "bos_dir": "NONE",
        "choch": False, "choch_price": 0,
        "phase": "RANGING", "strength": 0,
        "structure_text": "Insufficient data",
    }

    if len(highs) < 2 or len(lows) < 2:
        return result

    h_labels = []
    for i in range(len(highs)):
        if i == 0:
            h_labels.append({"type": "H", "label": "H", "price": highs[i]["price"], "idx": highs[i]["idx"]})
        else:
            if highs[i]["price"] > highs[i - 1]["price"]:
                h_labels.append({"type": "H", "label": "HH", "price": highs[i]["price"], "idx": highs[i]["idx"]})
            elif highs[i]["price"] < highs[i - 1]["price"]:
                h_labels.append({"type": "H", "label": "LH", "price": highs[i]["price"], "idx": highs[i]["idx"]})
            else:
                h_labels.append({"type": "H", "label": "EH", "price": highs[i]["price"], "idx": highs[i]["idx"]})

    l_labels = []
    for i in range(len(lows)):
        if i == 0:
            l_labels.append({"type": "L", "label": "L", "price": lows[i]["price"], "idx": lows[i]["idx"]})
        else:
            if lows[i]["price"] > lows[i - 1]["price"]:
                l_labels.append({"type": "L", "label": "HL", "price": lows[i]["price"], "idx": lows[i]["idx"]})
            elif lows[i]["price"] < lows[i - 1]["price"]:
                l_labels.append({"type": "L", "label": "LL", "price": lows[i]["price"], "idx": lows[i]["idx"]})
            else:
                l_labels.append({"type": "L", "label": "EL", "price": lows[i]["price"], "idx": lows[i]["idx"]})

    swing_map = sorted(h_labels + l_labels, key=lambda x: x["idx"])
    result["swing_map"] = swing_map[-8:]

    last_h = h_labels[-1] if h_labels else None
    prev_h = h_labels[-2] if len(h_labels) >= 2 else None
    last_l = l_labels[-1] if l_labels else None
    prev_l = l_labels[-2] if len(l_labels) >= 2 else None

    hh = last_h and prev_h and last_h["price"] > prev_h["price"]
    lh = last_h and prev_h and last_h["price"] < prev_h["price"]
    hl = last_l and prev_l and last_l["price"] > prev_l["price"]
    ll = last_l and prev_l and last_l["price"] < prev_l["price"]

    if hh and hl:
        result["trend"] = "UP"; result["pattern"] = "HH/HL"
    elif ll and lh:
        result["trend"] = "DOWN"; result["pattern"] = "LL/LH"
    elif hh and ll:
        result["trend"] = "CHOP"; result["pattern"] = "HH/LL (Expanding)"
    elif lh and hl:
        result["trend"] = "CHOP"; result["pattern"] = "LH/HL (Contracting)"
    else:
        result["trend"] = "NEUTRAL"; result["pattern"] = "N/A"

    bull_bos = sum(1 for h in h_labels[-6:] if h["label"] == "HH")
    bear_bos = sum(1 for l in l_labels[-6:] if l["label"] == "LL")
    if bull_bos >= bear_bos:
        result["bos_count"] = bull_bos; result["bos_dir"] = "BULL"
    else:
        result["bos_count"] = bear_bos; result["bos_dir"] = "BEAR"

    if len(h_labels) >= 3:
        if h_labels[-1]["label"] == "LH" and h_labels[-2]["label"] == "HH":
            result["choch"] = True
            result["choch_price"] = h_labels[-1]["price"]
    if len(l_labels) >= 3 and not result["choch"]:
        if l_labels[-1]["label"] == "HL" and l_labels[-2]["label"] == "LL":
            result["choch"] = True
            result["choch_price"] = l_labels[-1]["price"]

    curr_price = recent["close"].iloc[-1]
    if result["bos_count"] >= 2:
        if result["bos_dir"] == "BULL":
            last_sh = highs[-1]["price"] if highs else curr_price
            last_sl = lows[-1]["price"] if lows else curr_price
            mid = (last_sh + last_sl) / 2
            result["phase"] = "IMPULSE" if curr_price > mid else "CORRECTION"
        else:
            last_sh = highs[-1]["price"] if highs else curr_price
            last_sl = lows[-1]["price"] if lows else curr_price
            mid = (last_sh + last_sl) / 2
            result["phase"] = "IMPULSE" if curr_price < mid else "CORRECTION"
    else:
        result["phase"] = "RANGING"

    strength = 0
    strength += min(result["bos_count"], 5) * 8
    hh_count = sum(1 for h in h_labels[-4:] if h["label"] == "HH")
    hl_count = sum(1 for l in l_labels[-4:] if l["label"] == "HL")
    ll_count = sum(1 for l in l_labels[-4:] if l["label"] == "LL")
    lh_count = sum(1 for h in h_labels[-4:] if h["label"] == "LH")
    if result["trend"] == "UP":
        consistency = (hh_count + hl_count) / max(len(h_labels[-4:]) + len(l_labels[-4:]), 1)
    elif result["trend"] == "DOWN":
        consistency = (ll_count + lh_count) / max(len(h_labels[-4:]) + len(l_labels[-4:]), 1)
    else:
        consistency = 0
    strength += int(consistency * 30)
    if not result["choch"]:
        strength += 15
    if result["phase"] == "IMPULSE":
        strength += 15
    result["strength"] = min(100, strength)

    s_label = "STRONG" if result["strength"] >= 60 else "MODERATE" if result["strength"] >= 35 else "WEAK"
    choch_txt = " ⚠️CHoCH@" + format(result["choch_price"], ".2f") if result["choch"] else ""
    result["structure_text"] = (
        result["trend"] + " (" + result["pattern"] + ") "
        + str(result["bos_count"]) + " BOS "
        + result["phase"] + " "
        + s_label + " [" + str(result["strength"]) + "/100]"
        + choch_txt
    )

    return result


def mtf_trend(symbol):
    """Multi-TF market structure analysis (M15, M30, H1, H2, H4)."""
    tfs = {"M15": 8, "M30": 8, "H1": 12, "H2": 12, "H4": 15}
    result = {}
    for name, order in tfs.items():
        tf = TF_MAP.get(name)
        if tf is None:
            result[name] = "N/A"; continue
        df_tf = get_ohlcv(symbol, tf, max(200, order * 6))
        if df_tf is not None and len(df_tf) >= order * 4:
            ms = detect_market_structure(df_tf, n=order)
            result[name] = ms["trend"]
        else:
            result[name] = "N/A"
    return result
