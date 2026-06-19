"""Quant team — Smart Money Concepts + Fibonacci structure.

Contains: fractal swing detection, impulse moves, Fib zones/extensions/touch,
multi-structure unified Fib table, BOS/CHoCH market structure, multi-TF trend.
"""
from __future__ import annotations

import pandas as pd

try:
    from xtrade.data import TF_MAP, get_ohlcv          # dashboard: data layer
except ImportError:                                    # engine: no xtrade.data pkg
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

    # Body-close validation (guides 14/24): a higher high is a *genuine* structural
    # break only if the candle BODY closed beyond the prior swing high. A wick that
    # pokes above but whose body closes back inside is a liquidity sweep / fakeout,
    # not a valid HH — flagged ``sweep`` and ``body_confirmed=False`` so the impulse
    # layer can ignore it.
    for i in range(1, len(f_highs)):
        prev_high = f_highs[i - 1]["price"]
        if f_highs[i]["price"] > prev_high:
            f_highs[i]["label"] = "HH"
            f_highs[i]["body_confirmed"] = bool(f_highs[i]["body_price"] > prev_high)
        else:
            f_highs[i]["label"] = "LH"
            f_highs[i]["body_confirmed"] = True
        f_highs[i]["sweep"] = (f_highs[i]["label"] == "HH" and not f_highs[i]["body_confirmed"])
    if f_highs:
        f_highs[0]["label"] = "H"; f_highs[0]["body_confirmed"] = True; f_highs[0]["sweep"] = False

    # A lower low is a genuine break only if the body CLOSED below the prior low.
    for i in range(1, len(f_lows)):
        prev_low = f_lows[i - 1]["price"]
        if f_lows[i]["price"] < prev_low:
            f_lows[i]["label"] = "LL"
            f_lows[i]["body_confirmed"] = bool(f_lows[i]["body_price"] < prev_low)
        else:
            f_lows[i]["label"] = "HL"
            f_lows[i]["body_confirmed"] = True
        f_lows[i]["sweep"] = (f_lows[i]["label"] == "LL" and not f_lows[i]["body_confirmed"])
    if f_lows:
        f_lows[0]["label"] = "L"; f_lows[0]["body_confirmed"] = True; f_lows[0]["sweep"] = False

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
        # Body-close validation: a wick-only "HH" (a sweep) is not a valid break,
        # so it cannot define the impulse high. Legacy swings built without the
        # flag default to confirmed → backward-compatible.
        hh_list = [s for s in swings_h if s.get("label") in ["HH", "H"] and s.get("body_confirmed", True)]
        hl_list = [s for s in swings_l if s.get("label") in ["HL", "L"]]
        if hh_list and hl_list:
            impulse_high = hh_list[-1]["price"]
            valid_lows = [s for s in hl_list if s["idx"] < hh_list[-1]["idx"]]
            if valid_lows:
                impulse_low = valid_lows[-1]["price"]
                return impulse_high, impulse_low, True
        return max(s["price"] for s in swings_h), min(s["price"] for s in swings_l[-3:]), False
    else:
        # Body-close validation: a wick-only "LL" (a sweep) can't define the impulse low.
        ll_list = [s for s in swings_l if s.get("label") in ["LL", "L"] and s.get("body_confirmed", True)]
        lh_list = [s for s in swings_h if s.get("label") in ["LH", "H"]]
        if ll_list and lh_list:
            impulse_low = ll_list[-1]["price"]
            valid_highs = [s for s in lh_list if s["idx"] < ll_list[-1]["idx"]]
            if valid_highs:
                impulse_high = valid_highs[-1]["price"]
                return impulse_high, impulse_low, True
        return max(s["price"] for s in swings_h[-3:]), min(s["price"] for s in swings_l), False


def _to_epoch(t):
    """Coerce a swing 'time' (unix-seconds int / pandas Timestamp / datetime /
    None) to int unix-seconds for the chart overlay — or None if unavailable."""
    if t is None:
        return None
    try:
        if hasattr(t, "timestamp"):      # pandas Timestamp / datetime
            return int(t.timestamp())
        return int(t)                     # numpy / python int epoch seconds
    except Exception:
        return None


def detect_double_top_bottom(df, lookback=120, fractal_n=5, adr=None, eq_tol=None):
    """Detect the most recent double top (M) / double bottom (W) + neckline break.

    A **double top** = the two most recent swing highs within ``eq_tol`` of each
    other, separated by a swing low (the **neckline**); **confirmed** when the
    latest close is *below* the neckline (a body close — the same rigour as
    BOS/CHoCH). A **double bottom** is the mirror. ``eq_tol`` (the "equal"
    tolerance) defaults to ~10% of ADR, else ~0.1% of price, so it scales per
    instrument instead of a fixed pip count.

    Returns ``{type, dir, p1, p2, neckline, confirmed, entry_618, p1_time,
    p2_time, neck_time}`` or ``None``. ``entry_618`` is the 61.8% retrace of the
    reversal leg (the second extreme → the neckline) — the limit entry the
    Fibonacci / chart-pattern guides specify (see the Chart Patterns / Fibonacci
    concept pages). The ``*_time`` fields are unix-seconds for the two extremes
    and the neckline swing, so the chart can draw the M/W shape at the right
    bars; they are ``None`` when the frame carries no ``time`` column.
    """
    highs, lows, _dir, _sh, _sl = find_structure_swings(df, lookback, fractal_n)
    try:
        close = float(df["close"].iloc[-1])
    except Exception:
        return None
    if eq_tol is None:
        eq_tol = (adr * 0.10) if (adr and adr > 0) else abs(close) * 0.001
    eq_tol = max(eq_tol, 1e-9)

    # Double TOP — two most recent swing highs ~equal; neckline = lowest swing low between.
    if len(highs) >= 2:
        t1, t2 = highs[-2], highs[-1]
        if abs(t2["price"] - t1["price"]) <= eq_tol:
            between = [l for l in lows if t1["idx"] < l["idx"] < t2["idx"]]
            if between:
                neck = min(between, key=lambda l: l["price"])
                neckline = neck["price"]
                top = max(t1["price"], t2["price"])
                return {"type": "DOUBLE_TOP", "dir": "BEAR",
                        "p1": round(t1["price"], 6), "p2": round(t2["price"], 6),
                        "neckline": round(neckline, 6), "confirmed": bool(close < neckline),
                        "entry_618": round(neckline + 0.618 * (top - neckline), 6),
                        "p1_time": _to_epoch(t1.get("time")), "p2_time": _to_epoch(t2.get("time")),
                        "neck_time": _to_epoch(neck.get("time"))}

    # Double BOTTOM — mirror.
    if len(lows) >= 2:
        b1, b2 = lows[-2], lows[-1]
        if abs(b2["price"] - b1["price"]) <= eq_tol:
            between = [h for h in highs if b1["idx"] < h["idx"] < b2["idx"]]
            if between:
                neck = max(between, key=lambda h: h["price"])
                neckline = neck["price"]
                bot = min(b1["price"], b2["price"])
                return {"type": "DOUBLE_BOTTOM", "dir": "BULL",
                        "p1": round(b1["price"], 6), "p2": round(b2["price"], 6),
                        "neckline": round(neckline, 6), "confirmed": bool(close > neckline),
                        "entry_618": round(neckline - 0.618 * (neckline - bot), 6),
                        "p1_time": _to_epoch(b1.get("time")), "p2_time": _to_epoch(b2.get("time")),
                        "neck_time": _to_epoch(neck.get("time"))}
    return None


def _fit_line(points):
    """Ordinary least-squares fit through (x, y) points → (slope, intercept, r2),
    or None when undefined (n < 2 or zero x-variance). Pure Python — no numpy."""
    n = len(points)
    if n < 2:
        return None
    mx = sum(p[0] for p in points) / n
    my = sum(p[1] for p in points) / n
    sxx = sum((p[0] - mx) ** 2 for p in points)
    if sxx <= 0:
        return None
    slope = sum((p[0] - mx) * (p[1] - my) for p in points) / sxx
    intercept = my - slope * mx
    ss_tot = sum((p[1] - my) ** 2 for p in points)
    ss_res = sum((p[1] - (slope * p[0] + intercept)) ** 2 for p in points)
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 1.0
    return slope, intercept, r2


# How many of the most recent swings define each trendline, the minimum quality
# for a *named* pattern (a 2-point line fits perfectly, so the R² gate only bites
# once a line has ≥ 3 touches), and the flat-band: a line whose total move across
# the pattern span is < this fraction of an ADR reads as "flat".
_TL_SWINGS = 5
_TL_MIN_TOUCHES = 2
_TL_MIN_R2 = 0.55
_TL_FLAT_FRAC = 0.22
_TL_MAX_APEX_SPAN = 3.0     # apex must be ≤ this × the pattern span ahead, else it's a channel


def detect_wedge_triangle(df, lookback=120, fractal_n=5, adr=None):
    """Detect a converging wedge / triangle from the recent swing structure.

    Fits an OLS trendline to the last few swing highs (upper boundary) and lows
    (lower boundary), classifies the geometry into one of five converging
    patterns, locates the apex, and confirms a body-close breakout (the same
    rigour as :func:`detect_double_top_bottom`). Slopes are read as a fraction of
    ADR across the pattern span, so "flat / rising / falling" scales per
    instrument. Returns ``None`` when no clean converging structure fits.

    Shape::

        {type, dir, confirmed, breakout, entry,
         upper:{slope,r2,touches,t1,y1,t2,y2}, lower:{…},
         apex_t, apex_y, apex_bars,
         trendline:{upper_adr, lower_adr, state, apex_bars}}

    ``upper``/``lower`` each give two ``(time, price)`` endpoints (a chart
    segment) on the fitted line; ``apex_t``/``apex_y`` are the projected
    convergence point (only when within a near horizon). ``trendline`` is the
    always-returned price-action read — the broader convergence story even when
    no named pattern qualifies (broadening/channels stay unclassified here)."""
    try:
        recent = df.tail(lookback).reset_index(drop=True)
        n = len(recent)
        if n < fractal_n * 3 + 2:
            return None
        close = float(recent["close"].iloc[-1])
        last_idx = n - 1
        has_t = "time" in recent.columns
        last_epoch = _to_epoch(recent["time"].iloc[-1]) if has_t else None
        dt = None
        if has_t:
            ts = [t for t in (_to_epoch(recent["time"].iloc[i]) for i in range(n)) if t is not None]
            diffs = sorted(ts[i + 1] - ts[i] for i in range(len(ts) - 1) if ts[i + 1] > ts[i])
            dt = diffs[len(diffs) // 2] if diffs else None
    except Exception:
        return None

    highs, lows, _d, _sh, _sl = find_structure_swings(df, lookback, fractal_n)
    hi = highs[-_TL_SWINGS:] if highs else []
    lo = lows[-_TL_SWINGS:] if lows else []
    if len(hi) < _TL_MIN_TOUCHES or len(lo) < _TL_MIN_TOUCHES:
        return None

    up = _fit_line([(h["idx"], h["price"]) for h in hi])
    dn = _fit_line([(l["idx"], l["price"]) for l in lo])
    if up is None or dn is None:
        return None
    su, iu, r2u = up
    sl, il, r2l = dn
    # Reject a noisy multi-touch line (a 2-point line is exact → skip the gate).
    if (len(hi) >= 3 and r2u < _TL_MIN_R2) or (len(lo) >= 3 and r2l < _TL_MIN_R2):
        return None

    x0 = min(hi[0]["idx"], lo[0]["idx"])
    span = max(last_idx - x0, 1)
    adr_v = adr if adr and adr > 0 else max(1e-9, 0.01 * close)
    up_adr = su * span / adr_v          # line move across the pattern, in ADRs
    dn_adr = sl * span / adr_v

    def _dir3(v):                       # -1 falling / 0 flat / +1 rising
        return 0 if abs(v) < _TL_FLAT_FRAC else (1 if v > 0 else -1)
    du, dd = _dir3(up_adr), _dir3(dn_adr)

    gap_now = (iu + su * last_idx) - (il + sl * last_idx)
    denom = sl - su                     # gap closes when the lower line rises faster
    apex_idx = (il - iu) / (su - sl) if (su - sl) != 0 else None
    apex_bars = int(round(apex_idx - last_idx)) if apex_idx is not None else None
    # A *meaningful* convergence: lines approaching, gap still open, and the apex
    # within a near horizon. A far apex (near-parallel lines) is a channel, not a
    # wedge/triangle — let it fall through to the trendline read.
    converging = bool(denom > 0 and gap_now > 0 and apex_idx is not None
                      and last_idx < apex_idx <= last_idx + _TL_MAX_APEX_SPAN * span)

    if denom > 0 and gap_now > 0:       # geometry only (may be a far/slow apex)
        state = "CONVERGING"
    elif abs(su - sl) * span < _TL_FLAT_FRAC * adr_v:
        state = "CHANNEL"
    else:
        state = "DIVERGING"
    trendline = {"upper_adr": round(up_adr, 3), "lower_adr": round(dn_adr, 3),
                 "state": state, "apex_bars": apex_bars}

    ptype, pdir = None, "NEUTRAL"
    if converging:
        if du > 0 and dd > 0:
            ptype, pdir = "RISING_WEDGE", "BEAR"
        elif du < 0 and dd < 0:
            ptype, pdir = "FALLING_WEDGE", "BULL"
        elif du == 0 and dd > 0:
            ptype, pdir = "ASC_TRIANGLE", "BULL"
        elif du < 0 and dd == 0:
            ptype, pdir = "DESC_TRIANGLE", "BEAR"
        elif du < 0 and dd > 0:
            ptype, pdir = "SYM_TRIANGLE", "NEUTRAL"

    if ptype is None:                   # no named converging pattern → read only
        return {"type": None, "dir": "NEUTRAL", "confirmed": False, "breakout": None,
                "entry": None, "upper": None, "lower": None,
                "apex_t": None, "apex_y": None, "apex_bars": apex_bars,
                "trendline": trendline}

    upper_last = iu + su * last_idx
    lower_last = il + sl * last_idx
    breakout = "UP" if close > upper_last else "DOWN" if close < lower_last else None
    if ptype == "SYM_TRIANGLE" and breakout:
        pdir = "BULL" if breakout == "UP" else "BEAR"
    confirmed = bool((pdir == "BULL" and breakout == "UP")
                     or (pdir == "BEAR" and breakout == "DOWN"))
    entry = round(upper_last if pdir == "BULL" else lower_last, 6)

    # Projected apex epoch (only when within a near horizon, so the chart's time
    # axis isn't stretched by a far convergence).
    apex_t = apex_y = None
    if (apex_idx is not None and last_epoch is not None and dt
            and apex_bars is not None and 0 < apex_bars <= 14):
        apex_y = round(iu + su * apex_idx, 6)        # true apex (both lines meet)
        apex_t = last_epoch + int(round(apex_idx - last_idx)) * int(dt)

    def _line(s, b, r2, swings):
        return {"slope": round(s, 8), "r2": round(r2, 3), "touches": len(swings),
                "t1": _to_epoch(swings[0].get("time")), "y1": round(b + s * swings[0]["idx"], 6),
                "t2": last_epoch, "y2": round(b + s * last_idx, 6)}

    return {
        "type": ptype, "dir": pdir, "confirmed": confirmed, "breakout": breakout,
        "entry": entry,
        "upper": _line(su, iu, r2u, hi),
        "lower": _line(sl, il, r2l, lo),
        "apex_t": apex_t, "apex_y": apex_y, "apex_bars": apex_bars,
        "trendline": trendline,
    }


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
                          "body_price": max(recent["open"].iloc[i], recent["close"].iloc[i]),
                          "time": recent["time"].iloc[i] if "time" in recent.columns else None})
        wl = recent["low"].iloc[i - n:i + n + 1].values
        if recent["low"].iloc[i] == min(wl):
            lows.append({"idx": i, "price": recent["low"].iloc[i],
                         "body_price": min(recent["open"].iloc[i], recent["close"].iloc[i]),
                         "time": recent["time"].iloc[i] if "time" in recent.columns else None})

    result = {
        "trend": "NEUTRAL", "pattern": "N/A",
        "swing_highs": highs, "swing_lows": lows,
        "swing_map": [], "bos_count": 0, "bos_dir": "NONE",
        "choch": False, "choch_price": 0, "choch_dir": "NONE", "choch_vetoed": False,
        "phase": "RANGING", "strength": 0,
        "structure_text": "Insufficient data",
    }

    if len(highs) < 2 or len(lows) < 2:
        return result

    # Body-close validation (guides 14/24): a higher-high / lower-low is a genuine
    # break only if the candle BODY closed beyond the prior swing; a wick-only
    # poke is a sweep (body_confirmed=False) and is ignored by the break/CHoCH logic.
    h_labels = []
    for i in range(len(highs)):
        if i == 0:
            h_labels.append({"type": "H", "label": "H", "price": highs[i]["price"], "idx": highs[i]["idx"],
                             "body_confirmed": True, "sweep": False})
        else:
            prev = highs[i - 1]["price"]
            if highs[i]["price"] > prev:
                conf = bool(highs[i].get("body_price", highs[i]["price"]) > prev)
                h_labels.append({"type": "H", "label": "HH", "price": highs[i]["price"], "idx": highs[i]["idx"],
                                 "body_confirmed": conf, "sweep": not conf})
            elif highs[i]["price"] < prev:
                h_labels.append({"type": "H", "label": "LH", "price": highs[i]["price"], "idx": highs[i]["idx"],
                                 "body_confirmed": True, "sweep": False})
            else:
                h_labels.append({"type": "H", "label": "EH", "price": highs[i]["price"], "idx": highs[i]["idx"],
                                 "body_confirmed": True, "sweep": False})

    l_labels = []
    for i in range(len(lows)):
        if i == 0:
            l_labels.append({"type": "L", "label": "L", "price": lows[i]["price"], "idx": lows[i]["idx"],
                             "body_confirmed": True, "sweep": False})
        else:
            prev = lows[i - 1]["price"]
            if lows[i]["price"] > prev:
                l_labels.append({"type": "L", "label": "HL", "price": lows[i]["price"], "idx": lows[i]["idx"],
                                 "body_confirmed": True, "sweep": False})
            elif lows[i]["price"] < prev:
                conf = bool(lows[i].get("body_price", lows[i]["price"]) < prev)
                l_labels.append({"type": "L", "label": "LL", "price": lows[i]["price"], "idx": lows[i]["idx"],
                                 "body_confirmed": conf, "sweep": not conf})
            else:
                l_labels.append({"type": "L", "label": "EL", "price": lows[i]["price"], "idx": lows[i]["idx"],
                                 "body_confirmed": True, "sweep": False})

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

    # Only body-confirmed breaks count as a BOS — wick-only HH/LL are sweeps.
    bull_bos = sum(1 for h in h_labels[-6:] if h["label"] == "HH" and h.get("body_confirmed", True))
    bear_bos = sum(1 for l in l_labels[-6:] if l["label"] == "LL" and l.get("body_confirmed", True))
    if bull_bos >= bear_bos:
        result["bos_count"] = bull_bos; result["bos_dir"] = "BULL"
    else:
        result["bos_count"] = bear_bos; result["bos_dir"] = "BEAR"

    # A CHoCH is only real off a genuine (body-confirmed) prior break: a wick-only
    # HH/LL was a sweep, so its "reversal" is not a true change of character.
    if len(h_labels) >= 3:
        if (h_labels[-1]["label"] == "LH" and h_labels[-2]["label"] == "HH"
                and h_labels[-2].get("body_confirmed", True)):
            result["choch"] = True
            result["choch_price"] = h_labels[-1]["price"]
            result["choch_dir"] = "BEARISH"
    if len(l_labels) >= 3 and not result["choch"]:
        if (l_labels[-1]["label"] == "HL" and l_labels[-2]["label"] == "LL"
                and l_labels[-2].get("body_confirmed", True)):
            result["choch"] = True
            result["choch_price"] = l_labels[-1]["price"]
            result["choch_dir"] = "BULLISH"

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
