"""Quant team — volume profile (VRVP) + flow indicators + divergence analysis.

MFI thresholds are read from xtrade.config.DEFAULTS but can be overridden per call.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from xtrade.config import DEFAULTS


def calc_vrvp(df, bins=24):
    """Volume Range Visible Profile: bins, POC, Value Area, HVN/LVN."""
    if df is None or len(df) < 10:
        return {"bins": [], "poc": 0, "va_high": 0, "va_low": 0,
                "hvn": [], "lvn": [], "total_vol": 0}

    price_high = df["high"].max()
    price_low = df["low"].min()
    price_range = price_high - price_low
    if price_range <= 0:
        return {"bins": [], "poc": 0, "va_high": 0, "va_low": 0,
                "hvn": [], "lvn": [], "total_vol": 0}

    bin_size = price_range / bins
    bin_data = []

    for i in range(bins):
        b_low = price_low + i * bin_size
        b_high = b_low + bin_size
        b_mid = (b_low + b_high) / 2
        bin_data.append({
            "price_low": round(b_low, 2), "price_high": round(b_high, 2),
            "price_mid": round(b_mid, 2),
            "total_vol": 0, "buy_vol": 0, "sell_vol": 0, "pct": 0
        })

    total_vol = 0
    for _, row in df.iterrows():
        vol = row.get("tick_volume", row.get("volume", 0))
        if vol <= 0: continue
        is_buy = row["close"] > row["open"]
        for b in bin_data:
            overlap_low = max(row["low"], b["price_low"])
            overlap_high = min(row["high"], b["price_high"])
            if overlap_high > overlap_low:
                bar_range = row["high"] - row["low"]
                if bar_range > 0:
                    frac = (overlap_high - overlap_low) / bar_range
                else:
                    frac = 1.0 / bins
                alloc = vol * frac
                b["total_vol"] += alloc
                if is_buy:
                    b["buy_vol"] += alloc
                else:
                    b["sell_vol"] += alloc
                total_vol += alloc

    if total_vol <= 0:
        return {"bins": bin_data, "poc": 0, "va_high": 0, "va_low": 0,
                "hvn": [], "lvn": [], "total_vol": 0}

    poc_vol = 0
    poc_price = 0
    for b in bin_data:
        b["pct"] = round(b["total_vol"] / total_vol * 100, 2)
        if b["total_vol"] > poc_vol:
            poc_vol = b["total_vol"]
            poc_price = b["price_mid"]

    sorted_bins = sorted(bin_data, key=lambda x: x["total_vol"], reverse=True)
    va_vol = 0
    va_target = total_vol * 0.70
    va_bins = []
    for b in sorted_bins:
        va_bins.append(b)
        va_vol += b["total_vol"]
        if va_vol >= va_target:
            break
    va_high = max(b["price_high"] for b in va_bins) if va_bins else price_high
    va_low = min(b["price_low"] for b in va_bins) if va_bins else price_low

    avg_vol = total_vol / bins if bins > 0 else 0
    hvn = [b for b in bin_data if b["total_vol"] > avg_vol * 1.5]
    lvn = [b for b in bin_data if 0 < b["total_vol"] < avg_vol * 0.5]

    return {
        "bins": bin_data,
        "poc": round(poc_price, 2),
        "poc_vol": round(poc_vol, 0),
        "va_high": round(va_high, 2),
        "va_low": round(va_low, 2),
        "hvn": hvn[:5],
        "lvn": lvn[:5],
        "total_vol": round(total_vol, 0),
    }


def calc_volume_all(df, mfi_period=14, obv_period=20, spike_mult=1.5):
    """Compute all volume indicators in one pass: MFI, OBV, CMF, A/D, divergence, exhaustion."""
    df = df.copy()
    # MT5 returns tick_volume as uint64. Cast to int64 so (bull_vol - bear_vol)
    # below doesn't underflow when bear > bull — uint64 wraparound produced
    # absurd ~1.8e+19 magnitudes that broke delta_momentum and downstream
    # divergence detection on red-dominant bars.
    if "tick_volume" in df.columns:
        df["tick_volume"] = df["tick_volume"].astype("int64")
    df["pdir"] = np.where(df["close"] > df["open"], 1, np.where(df["close"] < df["open"], -1, 0))
    df["bull_vol"] = np.where(df["pdir"] == 1, df["tick_volume"], 0)
    df["bear_vol"] = np.where(df["pdir"] == -1, df["tick_volume"], 0)
    df["neut_vol"] = np.where(df["pdir"] == 0, df["tick_volume"], 0)
    df["cum_delta"] = (df["bull_vol"] - df["bear_vol"]).cumsum()

    df["obv"] = 0
    obv_vals = [0] * len(df)
    obv_vals[0] = int(df.iloc[0]["tick_volume"])
    for i in range(1, len(df)):
        if df.iloc[i]["close"] > df.iloc[i - 1]["close"]:
            obv_vals[i] = obv_vals[i - 1] + int(df.iloc[i]["tick_volume"])
        elif df.iloc[i]["close"] < df.iloc[i - 1]["close"]:
            obv_vals[i] = obv_vals[i - 1] - int(df.iloc[i]["tick_volume"])
        else:
            obv_vals[i] = obv_vals[i - 1]
    df["obv"] = obv_vals
    df["obv_ema"] = df["obv"].ewm(span=obv_period, adjust=False).mean()

    df["vol_ma"] = df["tick_volume"].rolling(window=20).mean()
    df["vol_ratio"] = df["tick_volume"] / df["vol_ma"].replace(0, np.nan)
    df["vol_spike"] = df["vol_ratio"] > spike_mult

    df["tp"] = (df["high"] + df["low"] + df["close"]) / 3
    df["mf"] = df["tp"] * df["tick_volume"]
    df["pc"] = df["tp"].diff()
    df["pos_mf"] = np.where(df["pc"] > 0, df["mf"], 0)
    df["neg_mf"] = np.where(df["pc"] < 0, df["mf"], 0)
    ps = df["pos_mf"].rolling(window=mfi_period).sum()
    ns = df["neg_mf"].rolling(window=mfi_period).sum().replace(0, np.nan)
    df["mfi"] = 100 - (100 / (1 + ps / ns))

    hlr = (df["high"] - df["low"]).replace(0, np.nan)
    df["clv"] = ((df["close"] - df["low"]) - (df["high"] - df["close"])) / hlr
    df["clv"] = df["clv"].fillna(0)
    df["ad_line"] = (df["clv"] * df["tick_volume"]).cumsum()
    df["ad_ema"] = df["ad_line"].ewm(span=20, adjust=False).mean()
    df["mf_vol"] = df["clv"] * df["tick_volume"]
    vs = df["tick_volume"].rolling(window=20).sum().replace(0, np.nan)
    df["cmf"] = df["mf_vol"].rolling(window=20).sum() / vs

    delta_short = (df["bull_vol"] - df["bear_vol"]).rolling(5).sum()
    delta_long = (df["bull_vol"] - df["bear_vol"]).rolling(20).sum()
    df["delta_momentum"] = delta_short - delta_long * (5 / 20)

    price_roc = df["close"].pct_change(5) * 100
    vol_roc = df["tick_volume"].pct_change(5) * 100
    df["vp_divergence"] = 0
    df.loc[(price_roc < -0.1) & (vol_roc > 10), "vp_divergence"] = 1
    df.loc[(price_roc > 0.1) & (vol_roc < -10), "vp_divergence"] = -1

    df["streak"] = 0
    streak = 0
    for i in range(len(df)):
        if df.iloc[i]["pdir"] == 1:
            streak = max(1, streak + 1) if streak > 0 else 1
        elif df.iloc[i]["pdir"] == -1:
            streak = min(-1, streak - 1) if streak < 0 else -1
        else:
            streak = 0
        df.iloc[i, df.columns.get_loc("streak")] = streak

    df["exhaustion"] = 0
    for i in range(2, len(df)):
        if df.iloc[i - 1]["vol_spike"] if not pd.isna(df.iloc[i - 1].get("vol_spike", False)) else False:
            prev_dir = df.iloc[i - 1]["pdir"]
            curr_dir = df.iloc[i]["pdir"]
            if prev_dir == 1 and curr_dir == -1:
                df.iloc[i, df.columns.get_loc("exhaustion")] = -1
            elif prev_dir == -1 and curr_dir == 1:
                df.iloc[i, df.columns.get_loc("exhaustion")] = 1

    if "tp" in df.columns:
        session_tp_vol = (df["tp"] * df["tick_volume"]).cumsum()
        session_vol = df["tick_volume"].cumsum().replace(0, np.nan)
        df["vwap_line"] = session_tp_vol / session_vol
        df["vwap_dist"] = df["close"] - df["vwap_line"]
        vwap_std = df["vwap_dist"].rolling(20).std().fillna(0)
        df["vwap_band_upper"] = df["vwap_line"] + vwap_std
        df["vwap_band_lower"] = df["vwap_line"] - vwap_std

    return df


def analyze_volume_v2(df, *, mfi_overbought=None, mfi_oversold=None):
    """Volume Analysis v2 — weighted scoring + 5-star confirmation level.

    mfi_overbought / mfi_oversold default to xtrade.config.DEFAULTS values.
    """
    mfi_overbought = mfi_overbought if mfi_overbought is not None else DEFAULTS.mfi_overbought
    mfi_oversold = mfi_oversold if mfi_oversold is not None else DEFAULTS.mfi_oversold

    last = df.iloc[-1]
    signals = []
    scores = {}

    cd = last["cum_delta"]
    if cd > 0:
        scores["delta"] = (30, 0, 30)
        signals.append(f"✅ Volume Delta: +{cd:.0f} (แรงซื้อ)")
    elif cd < 0:
        scores["delta"] = (0, 30, 30)
        signals.append(f"⚠️ Volume Delta: {cd:.0f} (แรงขาย)")
    else:
        scores["delta"] = (0, 0, 30)

    if last["obv"] > last["obv_ema"]:
        scores["obv"] = (20, 0, 20)
        signals.append("✅ OBV: ↑ แนวโน้มขึ้น")
    else:
        scores["obv"] = (0, 20, 20)
        signals.append("⚠️ OBV: ↓ แนวโน้มลง")

    vr = last["vol_ratio"] if not pd.isna(last.get("vol_ratio", np.nan)) else 1.0
    if last.get("vol_spike", False):
        if last["pdir"] == 1:
            scores["spike"] = (15, 0, 15)
            signals.append(f"✅ Spike: {vr:.2f}x (Bullish)")
        elif last["pdir"] == -1:
            scores["spike"] = (0, 15, 15)
            signals.append(f"⚠️ Spike: {vr:.2f}x (Bearish)")
        else:
            scores["spike"] = (0, 0, 15)
    else:
        scores["spike"] = (0, 0, 15)

    mfi = last["mfi"] if not pd.isna(last.get("mfi", np.nan)) else 50
    if mfi < mfi_oversold:
        scores["mfi"] = (10, 0, 10)
        signals.append(f"✅ MFI: {mfi:.1f} (Oversold)")
    elif mfi > mfi_overbought:
        scores["mfi"] = (0, 10, 10)
        signals.append(f"⚠️ MFI: {mfi:.1f} (Overbought)")
    else:
        scores["mfi"] = (0, 0, 10)
        signals.append(f"🔹 MFI: {mfi:.1f} (Neutral)")

    if last["ad_line"] > last["ad_ema"]:
        scores["ad"] = (5, 0, 5); signals.append("✅ A/D: ↑ Accumulation")
    else:
        scores["ad"] = (0, 5, 5); signals.append("⚠️ A/D: ↓ Distribution")
    cmf = last["cmf"] if not pd.isna(last.get("cmf", np.nan)) else 0
    if cmf > 0.05:
        scores["cmf"] = (5, 0, 5); signals.append(f"✅ CMF: {cmf:.3f}")
    elif cmf < -0.05:
        scores["cmf"] = (0, 5, 5); signals.append(f"⚠️ CMF: {cmf:.3f}")
    else:
        scores["cmf"] = (0, 0, 5)

    dm = last.get("delta_momentum", 0)
    if not pd.isna(dm):
        if dm > 0:
            scores["delta_mom"] = (10, 0, 10)
            signals.append(f"✅ Delta Momentum: +{dm:.0f} (เร่งตัวซื้อ)")
        elif dm < 0:
            scores["delta_mom"] = (0, 10, 10)
            signals.append(f"⚠️ Delta Momentum: {dm:.0f} (เร่งตัวขาย)")
        else:
            scores["delta_mom"] = (0, 0, 10)
    else:
        scores["delta_mom"] = (0, 0, 10)

    vpd = last.get("vp_divergence", 0)
    if vpd == 1:
        scores["divergence"] = (15, 0, 15)
        signals.append("✅ V-P Divergence: Bullish (ราคาลง + Volume ขึ้น)")
    elif vpd == -1:
        scores["divergence"] = (0, 15, 15)
        signals.append("⚠️ V-P Divergence: Bearish (ราคาขึ้น + Volume ลง)")
    else:
        scores["divergence"] = (0, 0, 15)

    streak = last.get("streak", 0)
    if streak >= 3:
        scores["streak"] = (5, 0, 5)
        signals.append(f"✅ Streak: {streak} bars ซื้อติด")
    elif streak <= -3:
        scores["streak"] = (0, 5, 5)
        signals.append(f"⚠️ Streak: {abs(streak)} bars ขายติด")
    else:
        scores["streak"] = (0, 0, 5)

    exh = last.get("exhaustion", 0)
    exhaustion_note = ""
    if exh == 1:
        scores["exhaustion"] = (10, 0, 10)
        exhaustion_note = "⚡ BULLISH EXHAUSTION — แรงขายหมด!"
        signals.append("✅ Exhaustion: Bullish (Climax Sell → Reversal Up)")
    elif exh == -1:
        scores["exhaustion"] = (0, 10, 10)
        exhaustion_note = "⚡ BEARISH EXHAUSTION — แรงซื้อหมด!"
        signals.append("⚠️ Exhaustion: Bearish (Climax Buy → Reversal Down)")
    else:
        scores["exhaustion"] = (0, 0, 10)

    total_buy = sum(v[0] for v in scores.values())
    total_sell = sum(v[1] for v in scores.values())
    total_max = sum(v[2] for v in scores.values())

    total = total_buy + total_sell
    buy_pct = (total_buy / total * 100) if total > 0 else 50
    sell_pct = (total_sell / total * 100) if total > 0 else 50

    active_buy = sum(1 for v in scores.values() if v[0] > 0)
    active_sell = sum(1 for v in scores.values() if v[1] > 0)
    max_active = max(active_buy, active_sell)
    stars = min(5, max_active)

    if buy_pct > 65:
        signal = "BUY"
    elif sell_pct > 65:
        signal = "SELL"
    else:
        signal = "NEUTRAL"

    return {
        "buy_pct": round(buy_pct, 1), "sell_pct": round(sell_pct, 1),
        "signal": signal, "buy_score": total_buy, "sell_score": total_sell,
        "max_score": total_max, "signals": signals, "stars": stars,
        "volume_ratio": vr, "obv": last["obv"],
        "mfi": mfi, "cmf": cmf,
        "delta_momentum": dm if not pd.isna(dm) else 0,
        "vp_divergence": vpd, "streak": streak,
        "exhaustion": exh, "exhaustion_note": exhaustion_note,
        "scores": scores,
    }
