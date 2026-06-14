"""Quant team — indicators (pivots, ADR/ATR, stochastic, MA system, VWAP, volatility ratio)."""
from __future__ import annotations

import numpy as np
import pandas as pd


def calc_pivot(row):
    H, L, Cl = row["high"], row["low"], row["close"]
    P = (H + L + Cl) / 3
    R1 = 2 * P - L; R2 = P + (H - L); R3 = H + 2 * (P - L)
    S1 = 2 * P - H; S2 = P - (H - L); S3 = L - 2 * (H - P)
    return dict(P=round(P, 2), R1=round(R1, 2), R2=round(R2, 2), R3=round(R3, 2),
                S1=round(S1, 2), S2=round(S2, 2), S3=round(S3, 2))


def calc_developing_pivot(d_df):
    """Realtime pivot from today's H/L/C (changes each refresh)."""
    if d_df is None or len(d_df) < 2:
        return None, None
    today = d_df.iloc[-1]
    dev_piv = calc_pivot({"high": today["high"], "low": today["low"], "close": today["close"]})
    std_piv = calc_pivot(d_df.iloc[-2])
    delta_p = round(dev_piv["P"] - std_piv["P"], 2)
    return dev_piv, delta_p


def get_winter_levels(d_df, w_df, m_df):
    return {"D": calc_pivot(d_df.iloc[-2]), "W": calc_pivot(w_df.iloc[-2]), "M": calc_pivot(m_df.iloc[-2])}


def calc_adr(d_df, base=5):
    """ADR + percentile rank of today's range vs last 250 days."""
    adr_val = round((d_df["high"] - d_df["low"]).iloc[-(base + 1):-1].mean(), 2)
    ranges = (d_df["high"] - d_df["low"]).iloc[-251:-1]
    today_range = d_df["high"].iloc[-1] - d_df["low"].iloc[-1]
    if len(ranges) > 10 and today_range > 0:
        pct_rank = round((ranges < today_range).sum() / len(ranges) * 100, 1)
    else:
        pct_rank = 50.0
    return adr_val, pct_rank


def calc_atr_wilder(df, period=14):
    # Vectorized True Range. The previous row-by-row .apply() was the hot
    # spot in long backtests (called per-bar on growing slices) — pandas
    # vector ops are ~50-100× faster on the same input. Output is
    # numerically identical to the original.
    df = df.copy()
    pc = df["close"].shift(1)
    hl = df["high"] - df["low"]
    hpc = (df["high"] - pc).abs()
    lpc = (df["low"] - pc).abs()
    tr = pd.concat([hl, hpc, lpc], axis=1).max(axis=1)
    tr = tr.where(pc.notna(), hl)        # first row falls back to high-low
    df["tr"] = tr
    df["atr"] = df["tr"].ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    return round(df["atr"].iloc[-1], 2), df["atr"]


def calc_reach(d_df, adr):
    today = d_df.iloc[-1]; yc = d_df.iloc[-2]["close"]
    lr = today["high"] - today["low"]; ur = abs(today["close"] - today["open"])
    return (round(abs(today["close"] - yc) / adr * 100, 1) if adr > 0 else 0,
            round(ur / adr * 100, 1) if adr > 0 else 0,
            round(lr / adr * 100, 1) if adr > 0 else 0)


def calc_stochastic(df, k_period=14, d_period=3, smooth=3):
    """Stochastic oscillator (%K, %D)."""
    if df is None or len(df) < k_period + d_period:
        return {"k": 50, "d": 50, "signal": "NEUTRAL", "cross": None, "zone": "MID"}
    df = df.copy()
    low_min = df["low"].rolling(k_period).min()
    high_max = df["high"].rolling(k_period).max()
    raw_k = ((df["close"] - low_min) / (high_max - low_min).replace(0, np.nan)) * 100
    k_val = raw_k.rolling(smooth).mean()
    d_val = k_val.rolling(d_period).mean()
    k = round(k_val.iloc[-1], 1) if pd.notna(k_val.iloc[-1]) else 50
    d = round(d_val.iloc[-1], 1) if pd.notna(d_val.iloc[-1]) else 50
    k_prev = k_val.iloc[-2] if len(k_val) >= 2 and pd.notna(k_val.iloc[-2]) else k
    d_prev = d_val.iloc[-2] if len(d_val) >= 2 and pd.notna(d_val.iloc[-2]) else d
    if k > 80: zone = "OVERBOUGHT"
    elif k < 20: zone = "OVERSOLD"
    else: zone = "MID"
    cross = None
    if k_prev <= d_prev and k > d: cross = "BULL_CROSS"
    elif k_prev >= d_prev and k < d: cross = "BEAR_CROSS"
    if zone == "OVERSOLD" and cross == "BULL_CROSS": signal = "BUY"
    elif zone == "OVERBOUGHT" and cross == "BEAR_CROSS": signal = "SELL"
    elif k > d and k < 80: signal = "LEAN BUY"
    elif k < d and k > 20: signal = "LEAN SELL"
    else: signal = "NEUTRAL"
    return {"k": k, "d": d, "signal": signal, "cross": cross, "zone": zone,
            "k_prev": round(k_prev, 1), "d_prev": round(d_prev, 1)}


def calc_ma_system(df, ema_periods=[9, 21, 50, 200], sma_periods=[20, 50, 100, 200]):
    """EMA+SMA ribbon analysis with Golden/Death cross detection."""
    if df is None or len(df) < max(max(ema_periods), max(sma_periods)) + 5:
        return {"error": True}
    df = df.copy()
    curr_price = df["close"].iloc[-1]
    result = {"emas": {}, "smas": {}, "curr_price": curr_price}
    for p in ema_periods:
        ema = df["close"].ewm(span=p, adjust=False).mean()
        val = round(ema.iloc[-1], 2)
        val_prev = round(ema.iloc[-2], 2) if len(ema) >= 2 else val
        slope = "UP" if val > val_prev else "DOWN" if val < val_prev else "FLAT"
        above = curr_price > val
        dist = round(curr_price - val, 2)
        dist_pct = round(dist / val * 100, 3) if val > 0 else 0
        result["emas"][p] = {"value": val, "prev": val_prev, "slope": slope,
                              "above": above, "dist": dist, "dist_pct": dist_pct}
    for p in sma_periods:
        sma = df["close"].rolling(p).mean()
        val = round(sma.iloc[-1], 2) if pd.notna(sma.iloc[-1]) else 0
        val_prev = round(sma.iloc[-2], 2) if len(sma) >= 2 and pd.notna(sma.iloc[-2]) else val
        slope = "UP" if val > val_prev else "DOWN" if val < val_prev else "FLAT"
        above = curr_price > val
        dist = round(curr_price - val, 2)
        result["smas"][p] = {"value": val, "prev": val_prev, "slope": slope,
                              "above": above, "dist": dist}
    above_ema50 = result["emas"].get(50, {}).get("above", False)
    above_ema200 = result["emas"].get(200, {}).get("above", False)
    above_sma200 = result["smas"].get(200, {}).get("above", False)
    ema50 = result["emas"].get(50, {}).get("value", 0)
    ema200 = result["emas"].get(200, {}).get("value", 0)
    ema50_prev = result["emas"].get(50, {}).get("prev", 0)
    ema200_prev = result["emas"].get(200, {}).get("prev", 0)
    cross_type = None
    if ema50_prev <= ema200_prev and ema50 > ema200: cross_type = "GOLDEN CROSS"
    elif ema50_prev >= ema200_prev and ema50 < ema200: cross_type = "DEATH CROSS"
    all_ema_vals = [(p, result["emas"][p]["value"]) for p in sorted(ema_periods)]
    bullish_order = all(all_ema_vals[i][1] >= all_ema_vals[i + 1][1]
                        for i in range(len(all_ema_vals) - 1))
    bearish_order = all(all_ema_vals[i][1] <= all_ema_vals[i + 1][1]
                        for i in range(len(all_ema_vals) - 1))
    if bullish_order: alignment = "BULL ALIGNED"
    elif bearish_order: alignment = "BEAR ALIGNED"
    else: alignment = "MIXED"
    ema_short = result["emas"].get(9, {}).get("value", 0)
    ema_long = result["emas"].get(200, {}).get("value", 0)
    ribbon_width = round(abs(ema_short - ema_long), 2) if ema_long > 0 else 0
    ribbon_pct = round(ribbon_width / ema_long * 100, 3) if ema_long > 0 else 0
    ribbon_strength = "WIDE" if ribbon_pct > 1.0 else "NORMAL" if ribbon_pct > 0.3 else "TIGHT"
    all_ma_levels = []
    for p, data in result["emas"].items():
        all_ma_levels.append(("EMA" + str(p), data["value"], abs(data["dist"])))
    for p, data in result["smas"].items():
        all_ma_levels.append(("SMA" + str(p), data["value"], abs(data["dist"])))
    all_ma_levels.sort(key=lambda x: x[2])
    nearest_support = None
    nearest_resist = None
    for name, val, dist in all_ma_levels:
        if val < curr_price and nearest_support is None:
            nearest_support = (name, val)
        if val > curr_price and nearest_resist is None:
            nearest_resist = (name, val)
    bull_count = sum(1 for p in ema_periods if result["emas"][p]["above"])
    bear_count = len(ema_periods) - bull_count
    if bull_count == len(ema_periods) and alignment == "BULL ALIGNED":
        ma_signal = "STRONG BUY"; ma_bull_pct = 85
    elif bull_count >= 3:
        ma_signal = "BUY"; ma_bull_pct = 65
    elif bear_count == len(ema_periods) and alignment == "BEAR ALIGNED":
        ma_signal = "STRONG SELL"; ma_bull_pct = 15
    elif bear_count >= 3:
        ma_signal = "SELL"; ma_bull_pct = 35
    else:
        ma_signal = "NEUTRAL"; ma_bull_pct = 50
    result.update({
        "above_ema50": above_ema50, "above_ema200": above_ema200, "above_sma200": above_sma200,
        "cross_type": cross_type, "alignment": alignment,
        "ribbon_width": ribbon_width, "ribbon_pct": ribbon_pct, "ribbon_strength": ribbon_strength,
        "nearest_support": nearest_support, "nearest_resist": nearest_resist,
        "ma_signal": ma_signal, "ma_bull_pct": ma_bull_pct,
        "bull_count": bull_count, "bear_count": bear_count, "error": False,
    })
    return result


def calc_vwap(df):
    """VWAP + 1σ/2σ bands."""
    if df is None or len(df) < 5:
        fallback = df["close"].iloc[-1] if df is not None and len(df) > 0 else 0
        return fallback, 0, fallback, fallback, fallback, fallback
    df = df.copy(); df["tp"] = (df["high"] + df["low"] + df["close"]) / 3
    df["date"] = df["time"].dt.date; today = df["date"].iloc[-1]; sm = df["date"] == today
    fallback_price = round(df["close"].iloc[-1], 2)
    try:
        if sm.sum() > 0:
            s = df[sm].copy(); ctv = (s["tp"] * s["tick_volume"]).cumsum()
            cv = s["tick_volume"].cumsum().replace(0, np.nan); sv = ctv / cv
            v = round(sv.iloc[-1], 2) if pd.notna(sv.iloc[-1]) else fallback_price
            vwap_series = sv.ffill().fillna(fallback_price)
            sq_dev = s["tick_volume"] * (s["tp"] - vwap_series) ** 2
            var = sq_dev.cumsum() / cv.replace(0, np.nan)
            std = var.apply(lambda x: x ** 0.5 if pd.notna(x) and x >= 0 and not np.isinf(x) else 0)
            sigma = round(std.iloc[-1], 2) if len(std) > 0 and pd.notna(std.iloc[-1]) and not np.isinf(std.iloc[-1]) else 0
        else:
            ctv = (df["tp"] * df["tick_volume"]).cumsum()
            cv = df["tick_volume"].cumsum().replace(0, np.nan); sv = ctv / cv
            v = round(sv.iloc[-1], 2) if pd.notna(sv.iloc[-1]) else fallback_price
            vwap_series = sv.ffill().fillna(fallback_price)
            sq_dev = df["tick_volume"] * (df["tp"] - vwap_series) ** 2
            var = sq_dev.cumsum() / cv.replace(0, np.nan)
            std = var.apply(lambda x: x ** 0.5 if pd.notna(x) and x >= 0 and not np.isinf(x) else 0)
            sigma = round(std.iloc[-1], 2) if len(std) > 0 and pd.notna(std.iloc[-1]) and not np.isinf(std.iloc[-1]) else 0
    except Exception:
        v = fallback_price; sigma = 0
    if np.isnan(v) or np.isinf(v): v = fallback_price
    if np.isnan(sigma) or np.isinf(sigma): sigma = 0
    b1u = round(v + sigma, 2); b1d = round(v - sigma, 2)
    b2u = round(v + sigma * 2, 2); b2d = round(v - sigma * 2, 2)
    return v, round(fallback_price - v, 2), b1u, b1d, b2u, b2d


def calc_mr_ms(piv):
    return dict(
        MR1=round((piv["P"] + piv["R1"]) / 2, 2),
        MR2=round((piv["R1"] + piv["R2"]) / 2, 2),
        MR3=round((piv["R2"] + piv["R3"]) / 2, 2),
        MS1=round((piv["S1"] + piv["P"]) / 2, 2),
        MS2=round((piv["S2"] + piv["S1"]) / 2, 2),
        MS3=round((piv["S3"] + piv["S2"]) / 2, 2),
    )


def get_vwap_zone(vwap_price, piv, mr_ms):
    levels = {"R3": piv["R3"], "R2": piv["R2"], "MR3": mr_ms["MR3"], "R1": piv["R1"], "MR2": mr_ms["MR2"],
              "MR1": mr_ms["MR1"], "P": piv["P"], "MS1": mr_ms["MS1"], "S1": piv["S1"], "MS2": mr_ms["MS2"],
              "S2": piv["S2"], "MS3": mr_ms["MS3"], "S3": piv["S3"]}
    sl = sorted(levels.items(), key=lambda x: x[1])
    zone = "Below S3"
    for i in range(len(sl) - 1):
        if sl[i][1] <= vwap_price <= sl[i + 1][1]:
            zone = f"{sl[i][0]}-{sl[i + 1][0]}"; break
    if vwap_price > sl[-1][1]: zone = f"Above {sl[-1][0]}"
    return zone


def calc_vr(d_df, adr):
    """Volatility Ratio = today_range / ADR."""
    today = d_df.iloc[-1]
    today_range = today["high"] - today["low"]
    return round(today_range / adr, 2) if adr > 0 else 0.0


def calc_rw(d_df, lookback=250):
    """Range Width — cumulative daily range sum."""
    recent = d_df.tail(lookback)
    rw = (recent["high"] - recent["low"]).sum()
    return round(rw, 1)


def calc_vwap_direction(df_h4, n=5):
    """Direction of VWAP slope over last N bars."""
    df = df_h4.copy()
    df["tp"] = (df["high"] + df["low"] + df["close"]) / 3
    cum_tp_vol = (df["tp"] * df["tick_volume"]).cumsum()
    cum_vol = df["tick_volume"].cumsum().replace(0, np.nan)
    df["vwap"] = cum_tp_vol / cum_vol
    if len(df) < n + 1: return "No", 0.0
    v_now = df["vwap"].iloc[-1]
    v_prev = df["vwap"].iloc[-n]
    if pd.isna(v_now) or pd.isna(v_prev): return "No", 0.0
    delta = v_now - v_prev
    if delta > 0.5: return "Up", round(delta, 2)
    elif delta < -0.5: return "Down", round(delta, 2)
    else: return "No", round(delta, 2)


def calc_rw_status(vr):
    if vr >= 1.2: return "HIGH"
    elif vr >= 0.6: return "MED"
    elif vr > 0: return "LOW"
    else: return "n/a"
