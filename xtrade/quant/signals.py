"""Quant team — signal generation, scoring, TD Sequential, market mode, scenario builders."""
from __future__ import annotations

import numpy as np
import pandas as pd

try:
    from xtrade.data import TF_MAP, get_ohlcv          # dashboard: data layer
except ImportError:                                    # engine: no xtrade.data pkg
    from xtrade.engineering.mt5_client import TF_MAP, get_ohlcv


def gen_quick_edge(curr_price, d_piv, mr_ms, m_probs, m_steps):
    """Quick directional edge summary: magnet, targets, continuation."""
    all_levels = [
        ("MR1", mr_ms["MR1"]), ("R1", d_piv["R1"]), ("MR2", mr_ms["MR2"]),
        ("R2", d_piv["R2"]), ("P", d_piv["P"]),
        ("MS1", mr_ms["MS1"]), ("S1", d_piv["S1"]), ("MS2", mr_ms["MS2"]),
        ("S2", d_piv["S2"]),
    ]
    all_levels.sort(key=lambda x: abs(x[1] - curr_price))
    magnet = all_levels[0][0] if all_levels else "P"
    magnet2 = all_levels[1][0] if len(all_levels) >= 2 else ""

    up_target = "R1"
    up_prob = m_probs.get("pR1", 0)
    dn_target = "S1"
    dn_prob = m_probs.get("pS1", 0)

    r1r2_cont = m_steps.get("up_r1r2", 0)
    s1s2_cont = m_steps.get("dn_s1s2", 0)

    lines = []
    lines.append(f"• แม่เหล็กใกล้สุด = {magnet} / {magnet2}")
    lines.append(f"• เป้าบนหลัก = {up_target} ({up_prob}%)")
    lines.append(f"• เป้าล่างหลัก = {dn_target} ({dn_prob}%)")
    if r1r2_cont > 0:
        qual = "ดี" if r1r2_cont > 40 else "ไม่เด่นมาก" if r1r2_cont > 25 else "ต่ำ"
        lines.append(f"• หากขึ้นถึง R1 continuation {qual} ({r1r2_cont:.1f}%)")
    if s1s2_cont > 0:
        qual = "ดี" if s1s2_cont > 40 else "ดีกว่าเล็กน้อย" if s1s2_cont > 25 else "ต่ำ"
        lines.append(f"• หากลงถึง S1 continuation {qual} ({s1s2_cont:.1f}%)")

    return lines, magnet, magnet2


def gen_one_line_summary(curr_price, d_piv, p_up, p_down, r1r2_cont, s1s2_cont):
    """One-line Thai market summary."""
    above_pivot = curr_price > d_piv["P"]
    dist_pivot = abs(curr_price - d_piv["P"])
    near_pivot = dist_pivot < (d_piv["R1"] - d_piv["P"]) * 0.3

    if p_up > 60 and above_pivot:
        return "ตลาดอยู่เหนือ Pivot — โอกาสขึ้นต่อชัดเจน (" + format(p_up, ".1f") + "%) เป้าถัดไป R1"
    elif p_up > 55 and near_pivot:
        pos = "เหนือ" if above_pivot else "ใต้"
        return "ตลาดอยู่" + pos + " Pivot เล็กน้อย — โอกาสแตะบนมากกว่า แต่โซน Pivot ยังเป็นสนามตัดสินหลัก"
    elif p_down > 60 and not above_pivot:
        return "ตลาดอยู่ใต้ Pivot — แรงกดลงชัดเจน (" + format(p_down, ".1f") + "%) ระวัง S1"
    elif p_down > 55:
        return "ตลาดมีแนวโน้มกดลง (" + format(p_down, ".1f") + "%) — ควรรอสัญญาณ rejection ก่อน BUY"
    elif abs(p_up - p_down) < 8:
        return "ตลาด sideways — Bull/Bear ใกล้เคียง (" + format(p_up, ".1f") + "/" + format(p_down, ".1f") + "%) รอ breakout"
    else:
        bias_txt = "ขึ้น" if p_up > p_down else "ลง"
        return "ตลาดเอียงทาง" + bias_txt + " (" + format(max(p_up, p_down), ".1f") + "%) — รอ confirmation จาก structure"


def generate_hint(signal, trend, p_up, p_down, confidence, reach_live, gate_thr=50):
    if reach_live > gate_thr:
        return "WAIT", f"(CHASE-gate) reach={reach_live:.1f}%"
    elif signal == "BUY" and trend in ["UP", "NEUTRAL"] and p_up > 55:
        return "BUY", f"bias↑ conf={confidence}%"
    elif signal == "SELL" and trend in ["DOWN", "NEUTRAL"] and p_down > 55:
        return "SELL", f"bias↓ conf={confidence}%"
    else:
        return "WAIT", "no clear setup"


def score_signal(df, piv, mr_ms, trend, p_up):
    """Multi-factor alpha ranking."""
    last = df.iloc[-1]; bull = bear = 0; reasons = []; curr = last["close"]
    if curr > piv["P"]:
        bull += 20; reasons.append(f"✅ Above Pivot P ({piv['P']:.2f})")
    else:
        bear += 20; reasons.append(f"⚠️ Below Pivot P ({piv['P']:.2f})")
    if curr > mr_ms["MR1"]:
        bull += 10; reasons.append(f"✅ Above MR1 ({mr_ms['MR1']:.2f})")
    else:
        bear += 10; reasons.append(f"⚠️ Below MR1 ({mr_ms['MR1']:.2f})")
    if trend == "UP":
        bull += 15; reasons.append("✅ Trend UP (HH/HL)")
    elif trend == "DOWN":
        bear += 15; reasons.append("⚠️ Trend DOWN (LL/LH)")
    if p_up > 60:
        bull += 20; reasons.append(f"✅ Prob(H) = {p_up:.1f}%")
    elif p_up < 40:
        bear += 20; reasons.append(f"⚠️ Prob(L) = {100 - p_up:.1f}%")
    df2 = df.copy(); df2["ema200"] = df2["close"].ewm(span=200, adjust=False).mean()
    ema200 = round(df2["ema200"].iloc[-1], 2)
    if curr > ema200:
        bull += 15; reasons.append(f"✅ Above EMA200 ({ema200:.2f})")
    else:
        bear += 15; reasons.append(f"⚠️ Below EMA200 ({ema200:.2f})")
    delta = df["close"].diff()
    gain = delta.where(delta > 0, 0).ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
    loss = -delta.where(delta < 0, 0).ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
    rsi_v = round((100 - 100 / (1 + gain / loss)).iloc[-1], 1)
    if rsi_v < 35:
        bull += 10; reasons.append(f"✅ RSI Oversold {rsi_v}")
    elif rsi_v > 65:
        bear += 10; reasons.append(f"⚠️ RSI Overbought {rsi_v}")
    df2["vol_dir"] = np.where(df2["close"] > df2["open"], 1, -1)
    cdelta = (df2["tick_volume"] * df2["vol_dir"]).rolling(10).sum().iloc[-1]
    if cdelta > 0:
        bull += 10; reasons.append("✅ Bullish Volume")
    else:
        bear += 10; reasons.append("⚠️ Bearish Volume")
    net = bull - bear
    if net > 30 and bull >= 50:
        sig = "BUY"; conf = min(bull, 100)
    elif net < -30 and bear >= 50:
        sig = "SELL"; conf = min(bear, 100)
    else:
        sig = "WAIT"; conf = 50
    return sig, conf, bull, bear, rsi_v, reasons


def get_context(curr, piv, mr_ms, trend):
    bu = trend in ["UP", "NEUTRAL"]; bc = "↑" if bu else "↓"; bt = "บน" if bu else "ล่าง"
    if curr > piv["R1"]:
        return f">> Context: R1-R2: bias{bc} ({bt}) โฟกัส {'R2' if bu else 'R1'}={piv['R2' if bu else 'R1']:.2f}"
    elif curr > mr_ms["MR1"]:
        return f">> Context: MR1-R1: bias{bc} ({bt}) โฟกัส R1={piv['R1']:.2f}"
    elif curr > piv["P"]:
        return f">> Context: P-MR1: bias{bc} ({bt}) โฟกัส {'MR1/R1' if bu else 'MS1/S1'}"
    elif curr > mr_ms["MS1"]:
        return f">> Context: MS1-P: bias{bc} ({bt}) โฟกัส {'P' if bu else 'S1'}={piv['P' if bu else 'S1']:.2f}"
    else:
        return f">> Context: Below MS1: bias{bc} ({bt}) โฟกัส {'S1' if bu else 'S2'}={piv['S1' if bu else 'S2']:.2f}"


def calc_anti_chase(piv, pct=0.2):
    br2 = round(piv["R2"] * pct / 100, 2)
    bs2 = round(piv["S2"] * pct / 100, 2)
    return br2, bs2, round(piv["R2"] - piv["P"], 2), round(piv["P"] - piv["S2"], 2)


def calc_td_sequential(df, compare_period=4):
    """TD Sequential (Tom DeMark): Setup 1-9 + Countdown 1-13."""
    n = len(df)
    if n < compare_period + 15:
        return {"setup_count": 0, "setup_type": "NONE", "countdown_count": 0,
                "countdown_type": "NONE", "signal": "NONE", "signal_strength": 0,
                "perfect": False, "bars": [], "active_countdown": False}

    close = df["close"].values
    high = df["high"].values
    low = df["low"].values

    setup_count = 0
    setup_type = "NONE"
    setup_completed = False
    setup_complete_idx = -1
    last_setup_type = "NONE"

    bar_setup = [0] * n

    buy_count = 0
    sell_count = 0

    for i in range(compare_period, n):
        if close[i] < close[i - compare_period]:
            buy_count += 1
            sell_count = 0
            bar_setup[i] = -buy_count
            if buy_count == 9:
                setup_completed = True
                setup_complete_idx = i
                last_setup_type = "BUY"
                buy_count = 0
        elif close[i] > close[i - compare_period]:
            sell_count += 1
            buy_count = 0
            bar_setup[i] = sell_count
            if sell_count == 9:
                setup_completed = True
                setup_complete_idx = i
                last_setup_type = "SELL"
                sell_count = 0
        else:
            buy_count = 0
            sell_count = 0
            bar_setup[i] = 0

    current_buy = 0
    current_sell = 0
    for i in range(n - 1, compare_period - 1, -1):
        if bar_setup[i] < 0:
            current_buy = abs(bar_setup[i])
            break
        elif bar_setup[i] > 0:
            current_sell = bar_setup[i]
            break
        else:
            break

    if current_buy > 0:
        setup_count = current_buy
        setup_type = "BUY_SETUP"
    elif current_sell > 0:
        setup_count = current_sell
        setup_type = "SELL_SETUP"

    perfect = False
    if setup_completed and setup_complete_idx >= 8:
        idx = setup_complete_idx
        if last_setup_type == "BUY":
            if idx >= 2:
                l6 = low[idx - 3] if idx >= 3 else low[idx]
                l7 = low[idx - 2]
                l8 = low[idx - 1]
                l9 = low[idx]
                perfect = (l8 < l6 and l8 < l7) or (l9 < l6 and l9 < l7)
        elif last_setup_type == "SELL":
            if idx >= 2:
                h6 = high[idx - 3] if idx >= 3 else high[idx]
                h7 = high[idx - 2]
                h8 = high[idx - 1]
                h9 = high[idx]
                perfect = (h8 > h6 and h8 > h7) or (h9 > h6 and h9 > h7)

    countdown_count = 0
    countdown_type = "NONE"
    active_countdown = False

    if setup_completed and setup_complete_idx > 0:
        active_countdown = True
        countdown_type = "BUY_CD" if last_setup_type == "BUY" else "SELL_CD"
        for i in range(setup_complete_idx + 1, n):
            if i < 2:
                continue
            if last_setup_type == "BUY":
                if close[i] <= low[i - 2]:
                    countdown_count += 1
            else:
                if close[i] >= high[i - 2]:
                    countdown_count += 1
            if countdown_count >= 13:
                break

    signal = "NONE"
    signal_strength = 0

    if countdown_count >= 13:
        signal = "BUY_13" if last_setup_type == "BUY" else "SELL_13"
        signal_strength = 90 if perfect else 80
    elif setup_count == 9:
        signal = "BUY_9" if setup_type == "BUY_SETUP" else "SELL_9"
        signal_strength = 70 if perfect else 55
    elif setup_count >= 7:
        signal = "NEAR_BUY_9" if setup_type == "BUY_SETUP" else "NEAR_SELL_9"
        signal_strength = 35
    elif countdown_count >= 10:
        signal = "NEAR_BUY_13" if countdown_type == "BUY_CD" else "NEAR_SELL_13"
        signal_strength = 50

    return {
        "setup_count": setup_count,
        "setup_type": setup_type,
        "countdown_count": countdown_count,
        "countdown_type": countdown_type,
        "signal": signal,
        "signal_strength": signal_strength,
        "perfect": perfect,
        "last_setup_type": last_setup_type,
        "active_countdown": active_countdown,
        "bar_setup": bar_setup,
    }


def td_multi_tf(symbol):
    """TD Sequential on H1, H4, D1 — confluence."""
    tfs = {"H1": 200, "H4": 200, "D1": 100}
    default = {"setup_count": 0, "setup_type": "NONE",
               "signal": "NONE", "signal_strength": 0,
               "countdown_count": 0, "countdown_type": "NONE",
               "perfect": False, "active_countdown": False}
    results = {}
    for name, bars in tfs.items():
        tf = TF_MAP.get(name)
        if tf is None:
            results[name] = dict(default); continue
        df_tf = get_ohlcv(symbol, tf, bars)
        if df_tf is not None and len(df_tf) >= 30:
            results[name] = calc_td_sequential(df_tf)
        else:
            results[name] = dict(default)
    return results


def map_confidence(conf_pct):
    if conf_pct >= 70: return "High"
    elif conf_pct >= 45: return "Med"
    else: return "Low"


def get_chase_adaptive(gate_thr, adr_cv):
    chase_on = gate_thr < 100
    adaptive_on = adr_cv > 0
    return chase_on, adaptive_on


def detect_market_mode(ms, vol_regime, sess_name, sess_active, adr_pctile,
                       trend_dir, trend_pat, curr_price, d_piv):
    """Decides SNIPER / FLOW / NO TRADE mode + Fib zone/style."""
    scores = {}
    reasons = []

    trend_score = 0
    if trend_pat in ["HH/HL", "LL/LH"]:
        trend_score += 2
        reasons.append(f"Structure: {trend_pat} (+2)")
    elif trend_dir in ["UP", "DOWN"]:
        trend_score += 1
        reasons.append(f"Trend: {trend_dir} (+1)")
    if ms.get("phase") == "IMPULSE":
        trend_score += 1
        reasons.append("Phase: IMPULSE (+1)")
    scores["trend"] = min(3, trend_score)

    mom_score = 0
    bos_count = ms.get("bos_count", 0)
    if bos_count >= 3:
        mom_score += 2
        reasons.append(f"BOS: {bos_count}x (+2)")
    elif bos_count >= 1:
        mom_score += 1
        reasons.append(f"BOS: {bos_count}x (+1)")
    strength = ms.get("strength", 0)
    if strength >= 60:
        mom_score = min(2, mom_score + 1)
    scores["momentum"] = mom_score

    vol_score = 0
    if vol_regime in ["HIGH", "EXTREME"]:
        vol_score = 2
        reasons.append(f"Vol: {vol_regime} (+2)")
    elif vol_regime == "NORMAL":
        vol_score = 1
        reasons.append("Vol: NORMAL (+1)")
    else:
        reasons.append("Vol: LOW (+0)")
    scores["volatility"] = vol_score

    sess_score = 0
    if sess_name in ["London", "New York", "London-NY"]:
        sess_score = 1
        reasons.append(f"Session: {sess_name} (+1)")
    else:
        reasons.append(f"Session: {sess_name} (+0)")
    scores["session"] = sess_score

    total = sum(scores.values())

    if not sess_active:
        mode = "NO TRADE"
        mode_reason = "ตลาดปิด"
    elif ms.get("choch") and strength < 30:
        mode = "NO TRADE"
        mode_reason = "CHoCH + Weak structure → รอ structure ใหม่"
    elif total >= 5:
        mode = "FLOW"
        mode_reason = f"Trend แรง + Momentum ชัด (score {total}/8)"
    elif total >= 3:
        if vol_regime in ["HIGH", "EXTREME"] and trend_score >= 2:
            mode = "FLOW"
            mode_reason = f"Trend + High Vol (score {total}/8)"
        else:
            mode = "SNIPER"
            mode_reason = f"มี trend แต่ยังไม่แรงพอ (score {total}/8)"
    elif total >= 1:
        mode = "SNIPER"
        mode_reason = f"ตลาดนิ่ง → รอจังหวะ (score {total}/8)"
    else:
        mode = "NO TRADE"
        mode_reason = f"ไม่มี edge (score {total}/8)"

    if mode == "SNIPER":
        fib_zone = "0.618 – 0.705"
        fib_ratios = [0.618, 0.705]
        entry_style = "รอ confluence ครบ: Fib + Liquidity + FVG/OB + Engulfing"
        rr_target = "1:3 – 1:10"
    elif mode == "FLOW":
        fib_zone = "0.382 – 0.500"
        fib_ratios = [0.382, 0.500]
        entry_style = "เข้าเมื่อ pullback + rejection (pin bar/engulfing)"
        rr_target = "1:1 – 1:2 + trail"
    else:
        fib_zone = "—"
        fib_ratios = []
        entry_style = "ไม่เข้า"
        rr_target = "—"

    return {
        "mode": mode, "mode_reason": mode_reason,
        "scores": scores, "total_score": total, "max_score": 8,
        "reasons": reasons,
        "fib_zone": fib_zone, "fib_ratios": fib_ratios,
        "entry_style": entry_style, "rr_target": rr_target,
        "bias": trend_dir,
    }


def scan_sniper_setup(df_ltf, ms_htf, fib_levels, ict_zones, curr_price, atr_val):
    """SNIPER scanner — 4-check confluence (Fib zone + sweep + ICT + rejection)."""
    if df_ltf is None or len(df_ltf) < 20:
        return None

    bias = ms_htf.get("trend", "N/A")
    if bias not in ["UP", "DOWN"]:
        return None

    in_fib_zone = None
    for lv in fib_levels:
        if lv.get("zone_name") in ["GOLDEN", "DEEP"]:
            if lv.get("zone_low", 0) <= curr_price <= lv.get("zone_high", 0):
                in_fib_zone = lv
                break
            dist = abs(curr_price - lv["price"])
            if dist < atr_val * 0.3:
                in_fib_zone = lv
                break
    if in_fib_zone is None:
        return {"ready": False, "missing": "NOT in Fib zone", "checks": [False, False, False, False]}

    has_sweep = False
    last_3 = df_ltf.tail(5)
    for _, bar in last_3.iterrows():
        body = abs(bar["close"] - bar["open"])
        total = bar["high"] - bar["low"]
        if total > 0:
            wick_ratio = 1 - (body / total)
            if wick_ratio > 0.5:
                has_sweep = True
                break

    has_ict = False
    near_ict = []
    all_near = ict_zones.get("all_near", [])
    for z in all_near:
        z_hi = z.get("high", z.get("top", 0))
        z_lo = z.get("low", z.get("bot", 0))
        if abs(curr_price - (z_hi + z_lo) / 2) < atr_val * 0.5:
            has_ict = True
            near_ict.append(z.get("detail", "")[:25])
            break

    has_rejection = False
    if len(df_ltf) >= 2:
        c0 = df_ltf.iloc[-1]
        c1 = df_ltf.iloc[-2]
        if bias == "UP":
            if c0["close"] > c0["open"] and c0["close"] > c1["high"]:
                has_rejection = True
            elif c0["close"] > c0["open"] and (c0["low"] < c1["low"]) and (c0["close"] > (c0["high"] + c0["low"]) / 2):
                has_rejection = True
        else:
            if c0["close"] < c0["open"] and c0["close"] < c1["low"]:
                has_rejection = True
            elif c0["close"] < c0["open"] and (c0["high"] > c1["high"]) and (c0["close"] < (c0["high"] + c0["low"]) / 2):
                has_rejection = True

    checks = [bool(in_fib_zone), has_sweep, has_ict, has_rejection]
    passed = sum(checks)

    if passed >= 4:
        status = "EXECUTE"
    elif passed >= 3:
        status = "READY"
    elif passed >= 2:
        status = "BUILDING"
    else:
        status = "SCANNING"

    entry_price = curr_price
    if bias == "UP":
        sl = in_fib_zone.get("zone_low", curr_price - atr_val) - atr_val * 0.1
        risk = entry_price - sl
        tp1 = entry_price + risk * 3
        tp2 = ms_htf.get("swing_highs", [{}])[-1].get("price", entry_price + risk * 5) if ms_htf.get("swing_highs") else entry_price + risk * 5
        tp3 = entry_price + risk * 5
    else:
        sl = in_fib_zone.get("zone_high", curr_price + atr_val) + atr_val * 0.1
        risk = sl - entry_price
        tp1 = entry_price - risk * 3
        tp2 = ms_htf.get("swing_lows", [{}])[-1].get("price", entry_price - risk * 5) if ms_htf.get("swing_lows") else entry_price - risk * 5
        tp3 = entry_price - risk * 5

    return {
        "ready": passed >= 3,
        "status": status, "passed": passed,
        "checks": checks,
        "check_labels": ["Fib Zone", "Liq Sweep", "FVG/OB", "Rejection"],
        "fib_level": in_fib_zone, "ict_detail": near_ict, "bias": bias,
        "entry": round(entry_price, 2),
        "sl": round(sl, 2),
        "tp1": round(tp1, 2), "tp2": round(tp2, 2), "tp3": round(tp3, 2),
        "rr": round(abs(tp1 - entry_price) / max(abs(entry_price - sl), 0.01), 1),
    }


def scan_flow_setup(df_ltf, ms_htf, fib_levels, curr_price, atr_val):
    """FLOW scanner — trend continuation (Fib 0.382-0.500 + rejection + structure intact)."""
    if df_ltf is None or len(df_ltf) < 15:
        return None

    bias = ms_htf.get("trend", "N/A")
    if bias not in ["UP", "DOWN"]:
        return None

    in_fib = None
    for lv in fib_levels:
        if lv.get("ratio") in [0.382, 0.500] or lv.get("zone_name") == "SHALLOW":
            if lv.get("zone_low", 0) <= curr_price <= lv.get("zone_high", 0):
                in_fib = lv
                break
            dist = abs(curr_price - lv["price"])
            if dist < atr_val * 0.4:
                in_fib = lv
                break

    has_reject = False
    if len(df_ltf) >= 2:
        c0 = df_ltf.iloc[-1]
        body = abs(c0["close"] - c0["open"])
        total = c0["high"] - c0["low"]
        if total > 0:
            body_ratio = body / total
            if bias == "UP" and c0["close"] > c0["open"] and body_ratio < 0.4:
                has_reject = True
            elif bias == "DOWN" and c0["close"] < c0["open"] and body_ratio < 0.4:
                has_reject = True
            c1 = df_ltf.iloc[-2]
            if bias == "UP" and c0["close"] > c1["high"] and c0["open"] < c1["low"]:
                has_reject = True
            elif bias == "DOWN" and c0["close"] < c1["low"] and c0["open"] > c1["high"]:
                has_reject = True

    struct_ok = not ms_htf.get("choch", False)

    checks = [bool(in_fib), has_reject, struct_ok]
    passed = sum(checks)

    if passed >= 3:
        status = "ENTER"
    elif passed >= 2:
        status = "READY"
    else:
        status = "WAIT"

    entry_price = curr_price
    if bias == "UP":
        sl = curr_price - atr_val * 1.2
        risk = entry_price - sl
        tp1 = entry_price + risk * 1
        tp2 = entry_price + risk * 2
    else:
        sl = curr_price + atr_val * 1.2
        risk = sl - entry_price
        tp1 = entry_price - risk * 1
        tp2 = entry_price - risk * 2

    return {
        "ready": passed >= 2,
        "status": status, "passed": passed,
        "checks": checks,
        "check_labels": ["Fib Zone", "Rejection", "Structure OK"],
        "fib_level": in_fib, "bias": bias,
        "entry": round(entry_price, 2),
        "sl": round(sl, 2),
        "tp1": round(tp1, 2), "tp2": round(tp2, 2),
        "rr": round(abs(tp1 - entry_price) / max(abs(entry_price - sl), 0.01), 1),
    }


def build_scenario_plan(curr_price, d_piv, mr_ms, trend_dir, ms, stop_hunt, rr_guide):
    """Scenarios A/B/C + Battle Summary."""
    above_pivot = curr_price > d_piv["P"]

    if above_pivot:
        a_cond = f"ยืนเหนือ {mr_ms['MR1']:.2f} (MR1)"
        a_confirm = f"เฟิร์มเมื่อผ่าน {d_piv['R1']:.2f} (R1)"
        a_targets = [("R1", d_piv["R1"]), ("MR2", mr_ms["MR2"]), ("R2", d_piv["R2"]), ("MR3", mr_ms["MR3"])]
        a_invalidate = f"หลุดกลับใต้ {d_piv['P']:.2f} (Pivot)"
    else:
        a_cond = f"ยืนเหนือ {d_piv['P']:.2f} (Pivot)"
        a_confirm = f"เฟิร์มเมื่อผ่าน {mr_ms['MR1']:.2f} (MR1)"
        a_targets = [("P", d_piv["P"]), ("MR1", mr_ms["MR1"]), ("R1", d_piv["R1"]), ("MR2", mr_ms["MR2"])]
        a_invalidate = f"หลุดกลับใต้ {mr_ms['MS1']:.2f} (MS1)"

    if above_pivot:
        b_cond = f"Reject โซน {mr_ms['MR1']:.2f}–{d_piv['R1']:.2f}"
        b_targets = [("P", d_piv["P"]), ("MS1", mr_ms["MS1"]), ("S1", d_piv["S1"]), ("MS2", mr_ms["MS2"])]
        b_invalidate = f"ยืนเหนือ {d_piv['R1']:.2f} (R1)"
    else:
        b_cond = f"หลุดใต้ {mr_ms['MS1']:.2f} (MS1)"
        b_targets = [("MS1", mr_ms["MS1"]), ("S1", d_piv["S1"]), ("MS2", mr_ms["MS2"]), ("S2", d_piv["S2"])]
        b_invalidate = f"กลับเหนือ {d_piv['P']:.2f} (Pivot)"

    if above_pivot:
        c_range = f"{d_piv['P']:.2f}–{mr_ms['MR1']:.2f}"
    else:
        c_range = f"{mr_ms['MS1']:.2f}–{d_piv['P']:.2f}"

    rr = rr_guide
    if rr["rr_l_r1"] > rr["rr_s_s1"] + 0.3:
        battle_bias = "BUY"
    elif rr["rr_s_s1"] > rr["rr_l_r1"] + 0.3:
        battle_bias = "SELL"
    else:
        battle_bias = "WAIT"

    return {
        "a": {"cond": a_cond, "confirm": a_confirm, "targets": a_targets, "invalidate": a_invalidate},
        "b": {"cond": b_cond, "targets": b_targets, "invalidate": b_invalidate},
        "c": {"range": c_range},
        "battle_bias": battle_bias,
        "above_pivot": above_pivot,
    }
