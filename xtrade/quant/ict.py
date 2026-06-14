"""Quant team — ICT zones (FVG/IFVG, Order Blocks, Demand/Supply, Liquidity, Confluence)."""
from __future__ import annotations

from xtrade.quant.smc import detect_market_structure


def ict_detect_fvg(df, scan_bars=50):
    """Fair Value Gap detector. Returns list sorted by distance to current price."""
    if len(df) < 5: return []
    results = []
    curr = df.iloc[-1]["close"]
    scan = min(scan_bars, len(df) - 3)

    for i in range(len(df) - scan, len(df) - 2):
        c1 = df.iloc[i]
        c3 = df.iloc[i + 2]

        if c3["low"] > c1["high"]:
            top = round(c3["low"], 2)
            bot = round(c1["high"], 2)
            mid = (top + bot) / 2
            filled = False
            for j in range(i + 3, min(i + 20, len(df))):
                if df.iloc[j]["low"] <= bot:
                    filled = True; break
            results.append({
                "dir": "BULL", "top": top, "bot": bot, "mid": mid,
                "filled": filled, "type": "IFVG" if filled else "FVG",
                "dist": round(abs(curr - mid), 2),
                "idx": i, "time": df.iloc[i]["time"] if "time" in df.columns else None,
                "detail": ("IFVG" if filled else "FVG") + " Bull " + str(bot) + "-" + str(top),
            })

        if c3["high"] < c1["low"]:
            top = round(c1["low"], 2)
            bot = round(c3["high"], 2)
            mid = (top + bot) / 2
            filled = False
            for j in range(i + 3, min(i + 20, len(df))):
                if df.iloc[j]["high"] >= top:
                    filled = True; break
            results.append({
                "dir": "BEAR", "top": top, "bot": bot, "mid": mid,
                "filled": filled, "type": "IFVG" if filled else "FVG",
                "dist": round(abs(curr - mid), 2),
                "idx": i, "time": df.iloc[i]["time"] if "time" in df.columns else None,
                "detail": ("IFVG" if filled else "FVG") + " Bear " + str(bot) + "-" + str(top),
            })

    results.sort(key=lambda x: x["dist"])
    return results


def ict_detect_ob(df, scan_bars=40):
    """Order Block: last opposing candle before impulsive move (body > 1.5× avg)."""
    if len(df) < 10: return []
    results = []
    curr = df.iloc[-1]["close"]
    avg_body = (df["close"] - df["open"]).abs().iloc[-50:].mean()
    if avg_body <= 0: return []

    scan = min(scan_bars, len(df) - 2)

    for i in range(len(df) - scan, len(df) - 1):
        bar = df.iloc[i]
        nxt = df.iloc[i + 1]
        impulse = abs(nxt["close"] - nxt["open"])
        if impulse < avg_body * 1.5: continue

        if nxt["close"] > nxt["open"] and bar["close"] < bar["open"]:
            ob_h = round(max(bar["open"], bar["close"]), 2)
            ob_l = round(min(bar["open"], bar["close"]), 2)
            mid = (ob_h + ob_l) / 2
            mitigated = False
            for j in range(i + 2, min(i + 30, len(df))):
                if df.iloc[j]["close"] < ob_l:
                    mitigated = True; break
            results.append({
                "dir": "BULL", "high": ob_h, "low": ob_l, "mid": mid,
                "mitigated": mitigated, "dist": round(abs(curr - mid), 2),
                "idx": i, "time": bar["time"] if "time" in df.columns else None,
                "detail": "Bull OB " + str(ob_l) + "-" + str(ob_h) + (" [mitigated]" if mitigated else " [fresh]"),
            })

        if nxt["close"] < nxt["open"] and bar["close"] > bar["open"]:
            ob_h = round(max(bar["open"], bar["close"]), 2)
            ob_l = round(min(bar["open"], bar["close"]), 2)
            mid = (ob_h + ob_l) / 2
            mitigated = False
            for j in range(i + 2, min(i + 30, len(df))):
                if df.iloc[j]["close"] > ob_h:
                    mitigated = True; break
            results.append({
                "dir": "BEAR", "high": ob_h, "low": ob_l, "mid": mid,
                "mitigated": mitigated, "dist": round(abs(curr - mid), 2),
                "idx": i, "time": bar["time"] if "time" in df.columns else None,
                "detail": "Bear OB " + str(ob_l) + "-" + str(ob_h) + (" [mitigated]" if mitigated else " [fresh]"),
            })

    results.sort(key=lambda x: x["dist"])
    return results


def ict_detect_demand_supply(df, ms_result, scan_bars=50):
    """Demand/Supply zones: origin of last BOS expansion."""
    if len(df) < 20: return []
    results = []
    curr = df.iloc[-1]["close"]

    s_highs = ms_result.get("swing_highs", [])
    s_lows = ms_result.get("swing_lows", [])

    bos_bull = []
    for i in range(1, len(s_highs)):
        if s_highs[i]["price"] > s_highs[i - 1]["price"]:
            bos_bull.append(s_highs[i])
    bos_bear = []
    for i in range(1, len(s_lows)):
        if s_lows[i]["price"] < s_lows[i - 1]["price"]:
            bos_bear.append(s_lows[i])

    for bos in bos_bull[-4:]:
        bos_idx = bos["idx"]
        for k in range(bos_idx + 1, min(bos_idx + 12, len(df))):
            if df.iloc[k]["close"] < df.iloc[k]["open"]:
                z_h = round(max(df.iloc[k]["open"], df.iloc[k]["close"]), 2)
                z_l = round(min(df.iloc[k]["open"], df.iloc[k]["close"]), 2)
                if z_h - z_l < 0.5: continue
                mid = (z_h + z_l) / 2
                mitigated = False
                for j in range(k - 1, max(0, k - 30), -1):
                    if df.iloc[j]["close"] < z_l - (z_h - z_l) * 0.3:
                        mitigated = True; break
                if not mitigated:
                    results.append({
                        "type": "DEMAND", "dir": "BULL", "high": z_h, "low": z_l,
                        "mid": mid, "dist": round(abs(curr - mid), 2),
                        "mitigated": False, "idx": k,
                        "time": df.iloc[k]["time"] if "time" in df.columns else None,
                        "detail": "Demand " + str(z_l) + "-" + str(z_h) + " [fresh]",
                    })
                break

    for bos in bos_bear[-4:]:
        bos_idx = bos["idx"]
        for k in range(bos_idx + 1, min(bos_idx + 12, len(df))):
            if df.iloc[k]["close"] > df.iloc[k]["open"]:
                z_h = round(max(df.iloc[k]["open"], df.iloc[k]["close"]), 2)
                z_l = round(min(df.iloc[k]["open"], df.iloc[k]["close"]), 2)
                if z_h - z_l < 0.5: continue
                mid = (z_h + z_l) / 2
                mitigated = False
                for j in range(k - 1, max(0, k - 30), -1):
                    if df.iloc[j]["close"] > z_h + (z_h - z_l) * 0.3:
                        mitigated = True; break
                if not mitigated:
                    results.append({
                        "type": "SUPPLY", "dir": "BEAR", "high": z_h, "low": z_l,
                        "mid": mid, "dist": round(abs(curr - mid), 2),
                        "mitigated": False, "idx": k,
                        "time": df.iloc[k]["time"] if "time" in df.columns else None,
                        "detail": "Supply " + str(z_l) + "-" + str(z_h) + " [fresh]",
                    })
                break

    results.sort(key=lambda x: x["dist"])
    return results


def ict_find_confluence(zones, d_piv, mr_ms, fib_levels, threshold=15):
    """Annotate each zone with pivot/Fib confluence matches."""
    ref_levels = []
    for k, v in d_piv.items():
        ref_levels.append((k, v))
    for k, v in mr_ms.items():
        ref_levels.append((k, v))
    for lv in fib_levels:
        if lv.get("stars", 0) >= 2:
            ref_levels.append(("Fib " + lv["label"], lv["price"]))

    for z in zones:
        matches = []
        z_lo = z.get("low", z.get("bot", 0))
        z_hi = z.get("high", z.get("top", 0))
        for name, price in ref_levels:
            if z_lo - threshold <= price <= z_hi + threshold:
                matches.append(name)
        z["confluence"] = matches
        z["conf_count"] = len(matches)
    return zones


def ict_detect_liquidity_levels(df, ms_result, scan_bars=80, eq_threshold=0.15):
    """Liquidity map: BSL (above), SSL (below), EQH/EQL clusters."""
    if len(df) < 20:
        return {"bsl": [], "ssl": [], "eqh": [], "eql": []}

    curr = df.iloc[-1]["close"]
    s_highs = ms_result.get("swing_highs", [])
    s_lows = ms_result.get("swing_lows", [])

    bsl = []
    for sh in s_highs:
        if sh["price"] > curr:
            bsl.append({
                "price": round(sh["price"], 2), "type": "BSL",
                "dist": round(sh["price"] - curr, 2),
                "strength": "NORMAL",
                "detail": "BSL " + format(sh["price"], ".2f"),
            })

    ssl = []
    for sl in s_lows:
        if sl["price"] < curr:
            ssl.append({
                "price": round(sl["price"], 2), "type": "SSL",
                "dist": round(curr - sl["price"], 2),
                "strength": "NORMAL",
                "detail": "SSL " + format(sl["price"], ".2f"),
            })

    eqh = []
    used_h = set()
    for i in range(len(s_highs)):
        if i in used_h: continue
        cluster = [s_highs[i]]
        for j in range(i + 1, len(s_highs)):
            if j in used_h: continue
            pct_diff = abs(s_highs[i]["price"] - s_highs[j]["price"]) / s_highs[i]["price"] * 100
            if pct_diff <= eq_threshold:
                cluster.append(s_highs[j])
                used_h.add(j)
        if len(cluster) >= 2:
            avg_price = round(sum(c["price"] for c in cluster) / len(cluster), 2)
            eqh.append({
                "price": avg_price, "type": "EQH",
                "count": len(cluster),
                "dist": round(abs(curr - avg_price), 2),
                "strength": "STRONG" if len(cluster) >= 3 else "MODERATE",
                "detail": "EQH ×" + str(len(cluster)) + " @" + format(avg_price, ".2f"),
            })
            for b in bsl:
                if abs(b["price"] - avg_price) <= avg_price * eq_threshold / 100:
                    b["strength"] = "STRONG (EQH ×" + str(len(cluster)) + ")"
        used_h.add(i)

    eql = []
    used_l = set()
    for i in range(len(s_lows)):
        if i in used_l: continue
        cluster = [s_lows[i]]
        for j in range(i + 1, len(s_lows)):
            if j in used_l: continue
            pct_diff = abs(s_lows[i]["price"] - s_lows[j]["price"]) / s_lows[i]["price"] * 100
            if pct_diff <= eq_threshold:
                cluster.append(s_lows[j])
                used_l.add(j)
        if len(cluster) >= 2:
            avg_price = round(sum(c["price"] for c in cluster) / len(cluster), 2)
            eql.append({
                "price": avg_price, "type": "EQL",
                "count": len(cluster),
                "dist": round(abs(curr - avg_price), 2),
                "strength": "STRONG" if len(cluster) >= 3 else "MODERATE",
                "detail": "EQL ×" + str(len(cluster)) + " @" + format(avg_price, ".2f"),
            })
            for s in ssl:
                if abs(s["price"] - avg_price) <= avg_price * eq_threshold / 100:
                    s["strength"] = "STRONG (EQL ×" + str(len(cluster)) + ")"
        used_l.add(i)

    bsl.sort(key=lambda x: x["dist"])
    ssl.sort(key=lambda x: x["dist"])
    eqh.sort(key=lambda x: x["dist"])
    eql.sort(key=lambda x: x["dist"])

    return {"bsl": bsl[:6], "ssl": ssl[:6], "eqh": eqh[:4], "eql": eql[:4]}


def ict_scan_all(df_h4, df_d, ms_h4, d_piv, mr_ms, fib_levels, curr_price, adr, vol_scale=1.0):
    """Full ICT scan: FVG + IFVG + OB + Demand/Supply on H4 + D1 + Liquidity."""
    result = {"fvg": [], "ifvg": [], "ob": [], "demand": [], "supply": [], "all_near": []}

    h4_fvg = ict_detect_fvg(df_h4, scan_bars=60)
    h4_ob = ict_detect_ob(df_h4, scan_bars=50)
    h4_ds = ict_detect_demand_supply(df_h4, ms_h4, scan_bars=60)

    if df_d is not None and len(df_d) >= 30:
        ms_d1 = detect_market_structure(df_d, n=10)
        d1_fvg = ict_detect_fvg(df_d, scan_bars=30)
        d1_ob = ict_detect_ob(df_d, scan_bars=25)
        d1_ds = ict_detect_demand_supply(df_d, ms_d1, scan_bars=30)
        for z in d1_fvg: z["tf"] = "D1"
        for z in d1_ob: z["tf"] = "D1"
        for z in d1_ds: z["tf"] = "D1"
    else:
        ms_d1 = None
        d1_fvg = d1_ob = d1_ds = []

    for z in h4_fvg: z["tf"] = "H4"
    for z in h4_ob: z["tf"] = "H4"
    for z in h4_ds: z["tf"] = "H4"

    all_fvg = h4_fvg + d1_fvg
    for f in all_fvg:
        if f["filled"]:
            result["ifvg"].append(f)
        else:
            result["fvg"].append(f)

    result["ob"] = [o for o in (h4_ob + d1_ob) if not o.get("mitigated", True)]
    for ds in (h4_ds + d1_ds):
        if ds["type"] == "DEMAND":
            result["demand"].append(ds)
        else:
            result["supply"].append(ds)

    max_dist = adr * 2 * vol_scale if adr > 0 else 500
    all_zones = result["fvg"] + result["ifvg"] + result["ob"] + result["demand"] + result["supply"]
    near = [z for z in all_zones if z["dist"] <= max_dist]

    conf_threshold = int(15 * vol_scale)
    near = ict_find_confluence(near, d_piv, mr_ms, fib_levels, threshold=conf_threshold)
    near.sort(key=lambda x: (-x["conf_count"], x["dist"]))
    result["all_near"] = near[:12]

    h4_liq = ict_detect_liquidity_levels(df_h4, ms_h4)
    result["liquidity"] = h4_liq
    if df_d is not None and len(df_d) >= 30:
        ms_d1_liq = ms_d1 if ms_d1 is not None else detect_market_structure(df_d, n=10)
        d1_liq = ict_detect_liquidity_levels(df_d, ms_d1_liq)
        for b in d1_liq["bsl"]:
            b["tf"] = "D1"; b["strength"] = b.get("strength", "") + " (D1)"
        for s in d1_liq["ssl"]:
            s["tf"] = "D1"; s["strength"] = s.get("strength", "") + " (D1)"
        result["liquidity"]["bsl"] = sorted(
            h4_liq["bsl"] + d1_liq["bsl"], key=lambda x: x["dist"])[:8]
        result["liquidity"]["ssl"] = sorted(
            h4_liq["ssl"] + d1_liq["ssl"], key=lambda x: x["dist"])[:8]
        result["liquidity"]["eqh"] = sorted(
            h4_liq["eqh"] + d1_liq["eqh"], key=lambda x: x["dist"])[:6]
        result["liquidity"]["eql"] = sorted(
            h4_liq["eql"] + d1_liq["eql"], key=lambda x: x["dist"])[:6]

    return result
