"""
xtrade.quant.signal_engine
===========================
Pure Signal Intelligence core — the 14-tool scorecard assembler (roadmap #1).

The **calculation core** of the dashboard's SG panel, split out of the root
``signal_engine.py`` adapter so the assembly is reusable by any frontend and
unit-testable without ``data_source`` (Phase 1b of the unified analytical brain
— *split fetch from calc*).

Everything here is pure: **built DataFrames + resolved context in → JSON-ready
payload out**, no IO, no network, no wall clock. The adapter fetches every frame
(intraday / daily / H4 / H1 / W1), resolves the news + session context, then
hands them to :func:`compose_signal_from_frames`, which assembles the 14-tool
scorecard, runs it through :func:`xtrade.quant.decision.ai_decision_engine`,
folds in the SMC confluence read, and shapes the payload.

Tools assembled (mirrors the 5-group taxonomy ``ai_decision_engine`` expects):

  group "trend"    → Trend H4 (w=20), MTF Trend (w=15)
  group "prob"     → Prob H/L (w=18), VWAP (w=10), Pivot (w=12)
  group "ict"      → ICT Zones (w=10), VRVP (w=8)
  group "flow"     → Volume Delta (w=8)
  group "reversal" → TD Sequential (w=12), Fib D1+W1 (w=15)

Auxiliary tools (contribute to weighted_bull, not to group_bias):
  RSI(14) (w=8), MA System (w=10), Reach (w=5), Session (w=4)

Robustness notes:

* Every xtrade helper that touches more than one timeframe (ICT, Fib) is
  wrapped in try/except so a single failure does not poison the whole verdict
  — that tool's bull_pct falls back to 50 (neutral) and the assembly continues.
* RSI is coerced to neutral 50 if a flat close series makes it NaN.
"""
from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pandas as pd

from xtrade.quant.decision import ai_decision_engine
from xtrade.quant.ict import ict_scan_all
from xtrade.quant.indicators import calc_adr, calc_atr_wilder, calc_pivot
from xtrade.quant.matrix import calc_matrix_probs_full, calc_matrix_steps_full
from xtrade.quant.signals import (
    build_scenario_plan, calc_td_sequential, gen_one_line_summary, gen_quick_edge,
    score_signal,
)
from xtrade.quant.smc import (
    build_stable_fib_table, detect_double_top_bottom, detect_market_structure,
    detect_wedge_triangle,
)
from xtrade.quant.volume import calc_vrvp
from xtrade.risk.regime import detect_volatility_regime
from xtrade.risk.stops import calc_atr_stop, calc_exec_rr_guide, calc_stop_hunt

_LOOKBACK = 250
# Chase Gate threshold: % of ADR consumed by today's range before mean-reversion
# entries are penalised. 70 mirrors the legacy default.
_GATE_THR = 70


# ─── Helpers ──────────────────────────────────────────────────────────────────


def _mid_levels(piv):
    """Six arithmetic midpoints between adjacent floor-trader pivots."""
    return {
        "MR1": (piv["P"] + piv["R1"]) / 2.0,
        "MR2": (piv["R1"] + piv["R2"]) / 2.0,
        "MR3": (piv["R2"] + piv["R3"]) / 2.0,
        "MS1": (piv["S1"] + piv["P"]) / 2.0,
        "MS2": (piv["S2"] + piv["S1"]) / 2.0,
        "MS3": (piv["S3"] + piv["S2"]) / 2.0,
    }


def _ensure_tick_volume(df):
    """score_signal / calc_vrvp index ``tick_volume``; data_source emits
    ``volume``. Alias once at ingest so downstream calls don't have to care."""
    if "tick_volume" not in df.columns and "volume" in df.columns:
        df["tick_volume"] = df["volume"]


def _round_price(p, _symbol):
    a = abs(p)
    if a >= 1000:
        return round(p, 2)
    if a >= 100:
        return round(p, 3)
    if a >= 1:
        return round(p, 5)
    return round(p, 8)


def _calc_vwap(df):
    """Session VWAP over the loaded intraday window. None when no volume data."""
    if df is None or len(df) < 5:
        return None
    typ = (df["high"] + df["low"] + df["close"]) / 3.0
    vol = df.get("tick_volume")
    if vol is None or vol.sum() <= 0:
        return None
    cum_pv = (typ * vol).cumsum()
    cum_v = vol.cumsum().replace(0, np.nan)
    last = (cum_pv / cum_v).iloc[-1]
    return None if pd.isna(last) else float(last)


def _detect_session(now_utc=None):
    """FX session classification by UTC time-of-day. Returns
    ``(name, active, overlap)``.

    Asian   23:00 – 08:00 UTC  (Tokyo)
    London  07:00 – 16:00 UTC
    NY      12:00 – 21:00 UTC
    Overlap 12:00 – 16:00 UTC  (London / NY — highest volume)
    """
    now = now_utc or datetime.now(UTC)
    if now.weekday() >= 5:
        return "CLOSED", False, False
    h = now.hour + now.minute / 60.0
    london = 7 <= h < 16
    ny = 12 <= h < 21
    asian = h >= 23 or h < 8
    if london and ny:
        return "LONDON/NY", True, True
    if london:
        return "LONDON", True, False
    if ny:
        return "NEW YORK", True, False
    if asian:
        return "ASIAN", True, False
    return "OFF-SESSION", False, False


def _live_pct_of_adr(df_d, _curr_price, adr):
    """Today's high-low range as a percentage of ADR. Chase indicator —
    a reading > GATE_THR means "the day's already moved a lot, watch for
    chase-style entries"."""
    if df_d is None or len(df_d) == 0 or adr <= 0:
        return 0.0
    today = df_d.iloc[-1]
    today_range = float(today["high"]) - float(today["low"])
    return float(min(150.0, today_range / adr * 100.0))


def _calc_ma_alignment(df):
    """SMA 20/50/200 stack reading. Returns ``{bull_pct, detail}``."""
    if len(df) < 200:
        return {"bull_pct": 50, "detail": "insufficient bars"}
    c = df["close"]
    sma20 = c.rolling(20).mean().iloc[-1]
    sma50 = c.rolling(50).mean().iloc[-1]
    sma200 = c.rolling(200).mean().iloc[-1]
    curr = c.iloc[-1]
    if curr > sma20 > sma50 > sma200:
        return {"bull_pct": 80, "detail": "perfect bull stack"}
    if curr < sma20 < sma50 < sma200:
        return {"bull_pct": 20, "detail": "perfect bear stack"}
    if curr > sma200 and curr > sma50:
        return {"bull_pct": 65, "detail": "above 50/200"}
    if curr < sma200 and curr < sma50:
        return {"bull_pct": 35, "detail": "below 50/200"}
    if curr > sma200:
        return {"bull_pct": 55, "detail": "above 200"}
    return {"bull_pct": 45, "detail": "below 200"}


def _calc_volume_delta(df, lookback=10):
    """Cumulative buy/sell volume over last N bars → BUY / SELL / NEUT verdict."""
    if df is None or len(df) < lookback or "tick_volume" not in df.columns:
        return {"signal": "NEUT", "buy_pct": 50, "sell_pct": 50, "stars": 0}
    recent = df.iloc[-lookback:]
    buy_vol = float(recent.loc[recent["close"] > recent["open"], "tick_volume"].sum())
    sell_vol = float(recent.loc[recent["close"] < recent["open"], "tick_volume"].sum())
    total = buy_vol + sell_vol
    if total <= 0:
        return {"signal": "NEUT", "buy_pct": 50, "sell_pct": 50, "stars": 0}
    buy_pct = round(buy_vol / total * 100, 1)
    sell_pct = round(100 - buy_pct, 1)
    if buy_pct >= 65:
        sig, stars = "BUY", 2 if buy_pct >= 75 else 1
    elif sell_pct >= 65:
        sig, stars = "SELL", 2 if sell_pct >= 75 else 1
    else:
        sig, stars = "NEUT", 0
    return {"signal": sig, "buy_pct": buy_pct, "sell_pct": sell_pct, "stars": stars}


def _build_fib(df_d, df_w, piv, mr_ms):
    """Multi-structure Fibonacci table (Major/Inter/Minor D1 + W1) with real
    historical touch probabilities and confluence stars.

    Delegates to :func:`build_stable_fib_table`, which walks the daily history
    per zone for touch probability (item 1) and folds in weekly zones when
    ``df_w`` is available (item 2). Returns the merged, star-ranked zone list;
    an empty list on any failure so the Fib tool degrades to neutral.
    """
    try:
        merged, _swing_info = build_stable_fib_table(
            df_d, df_w, df_d, piv, mr_ms,
            lookback=_LOOKBACK, adr_cv=1.0, adr_base=5)
        return merged
    except Exception:
        return []


# ─── Tool builders (each returns a dict for tool_scores) ──────────────────────


def _trend_h4(ms_h4):
    trend = ms_h4.get("trend", "NEUTRAL")
    pattern = ms_h4.get("pattern", "N/A")
    bull = 75 if trend == "UP" else 25 if trend == "DOWN" else 50
    bias = 1 if trend == "UP" else -1 if trend == "DOWN" else 0
    icon = "📈" if trend == "UP" else "📉" if trend == "DOWN" else "➡️"
    return {"name": "Trend H4", "icon": icon, "weight": 20,
            "bull_pct": bull, "bias": bias,
            "detail": f"{trend} ({pattern})"}


def _mtf_trend(ms_h1, ms_h4, ms_d):
    mtf = {"H4": ms_h4.get("trend", "NEUTRAL"),
           "D1": ms_d.get("trend", "NEUTRAL")}
    if ms_h1 is not None:
        mtf["H1"] = ms_h1.get("trend", "NEUTRAL")
    up = sum(1 for v in mtf.values() if v == "UP")
    dn = sum(1 for v in mtf.values() if v == "DOWN")
    total = len(mtf)
    # UP → 100, DOWN → 0, anything else (NEUTRAL / CHOP / N/A) → 50 so an
    # all-neutral read does not collapse to max-bear (a bug in the legacy
    # ``up / total`` formula).
    bull = sum(100 if v == "UP" else 0 if v == "DOWN" else 50
               for v in mtf.values()) / total if total > 0 else 50
    bias = 1 if up > dn + 1 else -1 if dn > up + 1 else 0
    return {"name": "MTF Trend", "icon": "🗺️", "weight": 15,
            "bull_pct": bull, "bias": bias,
            "detail": f"{up} UP / {dn} DN (of {total})"}


def _prob_hl(p_up, p_down):
    bias = 1 if p_up > 55 else -1 if p_down > 55 else 0
    return {"name": "Prob H/L", "icon": "🎲", "weight": 18,
            "bull_pct": p_up, "bias": bias,
            "detail": f"H:{p_up}% / L:{p_down}%"}


def _vwap_tool(curr_price, vwap):
    if vwap is None:
        return {"name": "VWAP", "icon": "🌊", "weight": 10,
                "bull_pct": 50, "bias": 0, "detail": "no vwap"}
    above = curr_price > vwap
    return {"name": "VWAP", "icon": "🌊", "weight": 10,
            "bull_pct": 70 if above else 30,
            "bias": 1 if above else -1,
            "detail": f"{'Above' if above else 'Below'} VWAP ({vwap:.2f})"}


def _pivot_tool(curr_price, piv):
    above = curr_price > piv["P"]
    return {"name": "Pivot", "icon": "📍", "weight": 12,
            "bull_pct": 65 if above else 35,
            "bias": 1 if above else -1,
            "detail": f"{'Above' if above else 'Below'} P={piv['P']:.2f}"}


def _ict_tool(curr_price, ict_near):
    bull_n = sum(1 for z in ict_near if z.get("dir") == "BULL")
    bear_n = sum(1 for z in ict_near if z.get("dir") == "BEAR")
    total = len(ict_near)
    if total == 0:
        return {"name": "ICT Zones", "icon": "🏦", "weight": 10,
                "bull_pct": 50, "bias": 0, "detail": "no zones nearby"}
    pct = bull_n / total * 100
    inside_demand = any(
        z.get("type") == "DEMAND"
        and z.get("low", 0) <= curr_price <= z.get("high", 0)
        for z in ict_near)
    inside_supply = any(
        z.get("type") == "SUPPLY"
        and z.get("low", 0) <= curr_price <= z.get("high", 0)
        for z in ict_near)
    if inside_demand:
        pct = min(85, pct + 20)
    if inside_supply:
        pct = max(15, pct - 20)
    pct = max(5, min(95, pct))
    bias = 1 if pct > 60 else -1 if pct < 40 else 0
    detail = f"{bull_n} Bull / {bear_n} Bear zones"
    if inside_demand:
        detail += " (IN Demand!)"
    elif inside_supply:
        detail += " (IN Supply!)"
    return {"name": "ICT Zones", "icon": "🏦", "weight": 10,
            "bull_pct": pct, "bias": bias, "detail": detail}


def _vrvp_tool(curr_price, vrvp):
    if not vrvp or vrvp.get("total_vol", 0) <= 0:
        return {"name": "VRVP", "icon": "📊", "weight": 8,
                "bull_pct": 50, "bias": 0, "detail": "no profile"}
    va_pos = ("INSIDE" if vrvp["va_low"] <= curr_price <= vrvp["va_high"]
              else "ABOVE" if curr_price > vrvp["va_high"] else "BELOW")
    poc_above = curr_price > vrvp["poc"]
    if va_pos == "ABOVE":
        bull, bias = 65, 1
    elif va_pos == "BELOW":
        bull, bias = 35, -1
    else:
        bull, bias = (55, 1) if poc_above else (45, -1)
    return {"name": "VRVP", "icon": "📊", "weight": 8,
            "bull_pct": bull, "bias": bias,
            "detail": f"{va_pos} VA | POC={vrvp['poc']:.2f}"}


def _volume_tool(df):
    vd = _calc_volume_delta(df, lookback=10)
    bias = 1 if vd["signal"] == "BUY" else -1 if vd["signal"] == "SELL" else 0
    stars = "⭐" * vd["stars"]
    return {"name": "Volume", "icon": "📊", "weight": 8,
            "bull_pct": vd["buy_pct"], "bias": bias,
            "detail": f"{vd['signal']} ({vd['buy_pct']}/{vd['sell_pct']}) {stars}".strip()}


def _td_tool(df_for_td):
    try:
        td = calc_td_sequential(df_for_td, compare_period=4)
    except Exception:
        td = {"signal": "NONE", "signal_strength": 0, "setup_count": 0,
              "setup_type": "NONE", "countdown_count": 0, "countdown_type": "NONE",
              "active_countdown": False, "perfect": False}
    sig, strength = td.get("signal", "NONE"), td.get("signal_strength", 0)
    if "BUY" in sig:
        bull = 55 + strength * 0.4
        bias = 1
    elif "SELL" in sig:
        bull = 45 - strength * 0.4
        bias = -1
    else:
        bull = 50
        bias = 0
    bull = max(5, min(95, bull))
    parts = []
    if td.get("setup_count", 0) > 0:
        parts.append(f"{td['setup_type'].replace('_SETUP', '')} {td['setup_count']}/9")
    if td.get("active_countdown"):
        parts.append(f"CD:{td.get('countdown_type', '').replace('_CD', '')} {td.get('countdown_count', 0)}/13")
    if td.get("perfect"):
        parts.append("★PERFECT")
    detail = " + ".join(parts) if parts else "no active setup"
    return {"name": "TD Sequential", "icon": "🔢", "weight": 12,
            "bull_pct": bull, "bias": bias, "detail": detail}


def _fib_tool(curr_price, adr, fib_levels):
    if not fib_levels or adr <= 0:
        return {"name": "Fib D1+W1", "icon": "📐", "weight": 15,
                "bull_pct": 50, "bias": 0, "detail": "no zone built"}
    # Prefer reliable (>=2-star confluence) zones; the nearest one within
    # 0.15 ADR of price is the one currently in play.
    reliable = [lv for lv in fib_levels if lv.get("stars", 0) >= 2]
    near = sorted(
        [lv for lv in reliable if abs(curr_price - lv["price"]) < adr * 0.15],
        key=lambda lv: abs(curr_price - lv["price"]))
    if not near:
        return {"name": "Fib D1+W1", "icon": "📐", "weight": 15,
                "bull_pct": 50, "bias": 0,
                "detail": f"{len(reliable)} reliable zones, none in range"}
    fn = near[0]
    if fn["type"] == "Retrace":
        bias = 1 if curr_price > fn["price"] else -1
        bull = 65 if curr_price > fn["price"] else 35
    else:
        bias = 1 if fn["price"] > curr_price else -1
        bull = 60 if fn["price"] > curr_price else 40
    stars = "★" * fn.get("stars", 1)
    prob = fn.get("prob", 0)
    w1 = " +W1" if "W1" in fn.get("sources", []) else ""
    return {"name": "Fib D1+W1", "icon": "📐", "weight": 15,
            "bull_pct": bull, "bias": bias,
            "detail": f"{fn['label']}{stars} @ {fn['price']:.2f} · {prob}% touch{w1}"}


def _rsi_tool(rsi_v):
    bull = max(5, min(95, 100 - rsi_v))
    bias = 1 if rsi_v < 35 else -1 if rsi_v > 65 else 0
    tag = " (Oversold)" if rsi_v < 35 else " (Overbought)" if rsi_v > 65 else " (Neutral)"
    return {"name": "RSI(14)", "icon": "📊", "weight": 8,
            "bull_pct": bull, "bias": bias,
            "detail": f"{rsi_v:.1f}{tag}"}


def _ma_tool(df):
    ma = _calc_ma_alignment(df)
    bias = 1 if ma["bull_pct"] > 55 else -1 if ma["bull_pct"] < 45 else 0
    return {"name": "MA System", "icon": "📈", "weight": 10,
            "bull_pct": ma["bull_pct"], "bias": bias, "detail": ma["detail"]}


def _reach_tool(live_pct):
    chase = live_pct > _GATE_THR
    bull = 30 if chase else 50
    bias = -1 if chase else 0
    tag = " → CHASE ZONE" if chase else " → room left" if live_pct < 60 else " → near saturation"
    return {"name": "Reach", "icon": "🏃", "weight": 5,
            "bull_pct": bull, "bias": bias,
            "detail": f"{live_pct:.0f}% of ADR{tag}"}


def _session_tool(sess_name, sess_active, sess_overlap):
    bias = 1 if sess_overlap else 0 if sess_active else -1
    detail = sess_name + (" · OVERLAP 🔥" if sess_overlap else "")
    return {"name": "Session", "icon": "🕐", "weight": 4,
            "bull_pct": 50, "bias": bias, "detail": detail}


# ── Intermarket Correlation Confluence (Phase 3) — auxiliary tool ─────────────
_CORR_WINDOW = 20       # daily-return lookback for the realized correlation
_CORR_MIN_R = 0.30      # |r| below this = no reliable relationship → neutral
_CORR_MIN_BARS = 25     # need at least this many daily bars on both legs


def _correlation_tool(corr, df_d):
    """Intermarket Correlation Confluence (auxiliary, weight 8).

    Weighs whether the symbol's move is *confirmed by its key driver* via the
    expected correlation — e.g. gold trades inverse to the dollar index, so a
    falling DXY corroborates a gold long. ``corr`` is **adapter-supplied** (the
    pure core does no IO): ``{driver, expected_sign, driver_daily DataFrame}``
    or ``None``.

    The realized correlation ``r`` (daily returns over ``_CORR_WINDOW``) must
    match the expected sign and clear ``_CORR_MIN_R`` for the relationship to
    count; then bull_pct leans toward the driver-IMPLIED direction
    (``expected_sign * driver_dir``) scaled by ``|r|``. A weak or broken
    relationship reads neutral, so a stale/decoupled driver never misleads.
    """
    NAME, ICON, W = "Correlation", "🔗", 8

    def neutral(detail):
        return {"name": NAME, "icon": ICON, "weight": W,
                "bull_pct": 50, "bias": 0, "detail": detail}

    if not corr or df_d is None or len(df_d) < _CORR_MIN_BARS:
        return neutral("no intermarket driver")
    driver = corr.get("driver", "?")
    exp = corr.get("expected_sign", 0)
    ddf = corr.get("driver_daily")
    if ddf is None or len(ddf) < _CORR_MIN_BARS or not exp:
        return neutral(f"{driver}: insufficient data")
    try:
        n = min(len(df_d), len(ddf))
        s = pd.Series(df_d["close"].to_numpy()[-n:]).pct_change()
        d = pd.Series(ddf["close"].to_numpy()[-n:]).pct_change()
        r = float(s.tail(_CORR_WINDOW).corr(d.tail(_CORR_WINDOW)))
        dn = ddf["close"].to_numpy()
        ref = dn[-min(6, len(dn))]
        driver_dir = 1 if dn[-1] > ref else -1 if dn[-1] < ref else 0
    except Exception:
        return neutral(f"{driver}: corr unavailable")
    if r != r:                                    # NaN (a flat series)
        return neutral(f"{driver}: r=n/a")
    if not (r * exp > 0 and abs(r) >= _CORR_MIN_R):
        return neutral(f"{driver} r={r:+.2f} — weak/broken, no confluence")
    implied = exp * driver_dir                    # symbol direction the driver implies
    push = int(round(35 * min(abs(r), 1.0)))
    bull = max(15, min(85, 50 + implied * push))
    arrow = "↑" if driver_dir > 0 else "↓" if driver_dir < 0 else "→"
    lean = "bull" if implied > 0 else "bear" if implied < 0 else "neutral"
    return {"name": NAME, "icon": ICON, "weight": W, "bull_pct": bull,
            "bias": (1 if implied > 0 else -1 if implied < 0 else 0),
            "detail": f"{driver}{arrow} r={r:+.2f} → {lean} confluence"}


def _attach_drill_targets(tool_scores, piv, vwap, vrvp, fib_levels):
    """Attach a ``drill`` list of ``{label, price}`` to each price-anchored
    tool so the frontend can draw those levels on the chart when the row is
    clicked (item 4). Tools with no meaningful chart annotation get ``[]``.
    """
    drill = {
        "Pivot": [{"label": "P", "price": round(float(piv["P"]), 4)}],
        "Prob H/L": [
            {"label": "R1", "price": round(float(piv["R1"]), 4)},
            {"label": "S1", "price": round(float(piv["S1"]), 4)},
        ],
    }
    if vwap is not None:
        drill["VWAP"] = [{"label": "VWAP", "price": round(float(vwap), 4)}]
    if vrvp and vrvp.get("total_vol", 0) > 0:
        drill["VRVP"] = [
            {"label": "POC", "price": round(float(vrvp["poc"]), 4)},
            {"label": "VAH", "price": round(float(vrvp["va_high"]), 4)},
            {"label": "VAL", "price": round(float(vrvp["va_low"]), 4)},
        ]
    if fib_levels:
        reliable = sorted(
            [z for z in fib_levels if z.get("stars", 0) >= 2],
            key=lambda z: -z.get("stars", 0))[:3]
        if reliable:
            drill["Fib D1+W1"] = [
                {"label": f"{z['label']} {'★' * z.get('stars', 1)}".strip(),
                 "price": round(float(z["price"]), 4)}
                for z in reliable]
    for t in tool_scores:
        t["drill"] = drill.get(t["name"], [])


# ─── SMC confluence validator (Phase 2 — vault integration) ──────────────────
# Validates the live setup against the documented SMC framework checklist (see
# the knowledge vault's "The SMC Trade Framework"). Each rule cites the exact
# concept note it enforces so the Signal panel can deep-link to it.

def _zone_lo_hi(z):
    """Price bounds of an FVG (top/bot) or a demand/supply zone (high/low)."""
    hi = z.get("top", z.get("high"))
    lo = z.get("bot", z.get("low"))
    try:
        return float(lo), float(hi)
    except (TypeError, ValueError):
        return None, None


def _choch_liquidity_veto(ms, ict_result, adr):
    """Liquidity overrides structure (guide 32 / [[Liquidity]]): a CHoCH whose
    broken level has an **unmitigated FVG or demand/supply zone just beyond it**
    is more likely a liquidity *sweep* than a true reversal — so veto the CHoCH.
    Mutates ``ms`` in place (clears ``choch``, sets ``choch_vetoed`` + reason, and
    strips the ⚠️CHoCH marker from ``structure_text`` so the UI/alerts agree)."""
    if not ms or not ms.get("choch"):
        return
    cdir = ms.get("choch_dir")
    if cdir not in ("BEARISH", "BULLISH"):
        return
    tol = (adr or 0) * 1.0
    if tol <= 0:
        tol = abs(float(ms.get("choch_price") or 0)) * 0.003 or 1e-9
    fvgs = ict_result.get("fvg", []) or []
    demand = ict_result.get("demand", []) or []
    supply = ict_result.get("supply", []) or []

    beyond, level = None, None
    if cdir == "BEARISH":
        s_lo = ms.get("swing_lows") or []
        if not s_lo:
            return
        level = float(s_lo[-1]["price"])              # broken low; "beyond" = below it
        for z in [z for z in fvgs if z.get("dir") == "BULL"] + list(demand):
            if z.get("filled") or z.get("mitigated"):
                continue
            lo, hi = _zone_lo_hi(z)
            if hi is None:
                continue
            if (level - tol) <= hi <= level + tol * 0.1:   # zone top just below the level
                beyond = z.get("type", "demand/FVG")
                break
    else:   # BULLISH
        s_hi = ms.get("swing_highs") or []
        if not s_hi:
            return
        level = float(s_hi[-1]["price"])              # broken high; "beyond" = above it
        for z in [z for z in fvgs if z.get("dir") == "BEAR"] + list(supply):
            if z.get("filled") or z.get("mitigated"):
                continue
            lo, hi = _zone_lo_hi(z)
            if lo is None:
                continue
            if (level - tol * 0.1) <= lo <= (level + tol):  # zone bottom just above the level
                beyond = z.get("type", "supply/FVG")
                break

    if beyond:
        ms["choch"] = False
        ms["choch_vetoed"] = True
        ms["choch_veto_reason"] = ("unmitigated " + str(beyond) + " just beyond "
                                   + format(level, ".4g") + " — liquidity sweep, not reversal")
        st = ms.get("structure_text", "")
        if " ⚠️CHoCH" in st:
            ms["structure_text"] = st.split(" ⚠️CHoCH")[0] + " (CHoCH→sweep)"


_WEDGE_LABELS = {
    "RISING_WEDGE": "Rising Wedge", "FALLING_WEDGE": "Falling Wedge",
    "ASC_TRIANGLE": "Asc Triangle", "DESC_TRIANGLE": "Desc Triangle",
    "SYM_TRIANGLE": "Sym Triangle",
}


def _pattern_candidate(p, kind):
    """(bull_pct, label, confirmed) for a double-top/bottom or wedge/triangle, or
    None when absent. Double bottom / falling wedge / ascending triangle read
    bullish; their mirrors bearish; a symmetric triangle is neutral until it
    breaks. Conviction strengthens once the break is confirmed."""
    if not p or not p.get("type"):
        return None
    confirmed = bool(p.get("confirmed"))
    if kind == "double":
        is_bull = p.get("dir") == "BULL"
        bull = (80 if confirmed else 60) if is_bull else (20 if confirmed else 40)
        label = "Double Bottom" if is_bull else "Double Top"
    else:
        d = p.get("dir")
        bull = (78 if confirmed else 60) if d == "BULL" else \
               (22 if confirmed else 40) if d == "BEAR" else 50
        label = _WEDGE_LABELS.get(p.get("type"), "Wedge/Triangle")
    return bull, label, confirmed


def _pattern_tool(double_pattern, wedge_pattern=None):
    """Strongest chart pattern (double top/bottom OR wedge/triangle) as a single
    14-tool scorecard slot — folding the wedge/triangle in here keeps the tool
    count (and the tuned ai_decision_engine weighting) stable. Picks whichever
    candidate is furthest from neutral."""
    cands = [c for c in (_pattern_candidate(double_pattern, "double"),
                         _pattern_candidate(wedge_pattern, "wedge")) if c]
    if not cands:
        return {"name": "Pattern", "icon": "📐", "weight": 12,
                "bull_pct": 50, "bias": 0, "detail": "no chart pattern"}
    bull, label, confirmed = max(cands, key=lambda c: abs(c[0] - 50))
    bias = 1 if bull > 55 else -1 if bull < 45 else 0
    return {"name": "Pattern", "icon": "📐", "weight": 12,
            "bull_pct": bull, "bias": bias,
            "detail": f"{label} {'confirmed' if confirmed else 'forming'}"}


def _cascade_state(smc, ms):
    """Auto-cascade trigger — the 5-rule SMC confluence read as a state machine
    (the GOLD AI PRO 'HTF zone × LTF sweep/break' loop). The *setup* rules form
    the ARMED state; rule #3 (liquidity swept) plus a directional structure break
    fire the TRIGGER. Pure function of the confluence result + structure, so the
    payload and the SSE alert read the same logic."""
    checks = {c.get("rule"): c.get("pass") for c in (smc.get("checks") or [])}
    bias = smc.get("bias", "NEUTRAL")
    setup_keys = ("Trend aligned (D1 = H4)", "OB + FVG point of interest",
                  "Correct premium/discount half", "Room to opposing liquidity")
    setup_ok = sum(1 for k in setup_keys if checks.get(k)) >= 3
    swept = bool(checks.get("Liquidity swept (inducement cleared)"))
    bos_dir = (ms or {}).get("bos_dir")
    dir_ok = ((bias == "BULLISH" and bos_dir == "BULL")
              or (bias == "BEARISH" and bos_dir == "BEAR"))
    if bias == "NEUTRAL" or not setup_ok:
        state = "DISARMED"
    elif swept and dir_ok:
        state = "TRIGGERED"
    else:
        state = "ARMED"
    reason = ("setup invalid" if state == "DISARMED"
              else f"swept + {bos_dir} break — entry firing" if state == "TRIGGERED"
              else "setup valid — awaiting sweep + structure break")
    return {"state": state, "bias": bias, "setup_ok": setup_ok,
            "swept": swept, "dir_ok": dir_ok, "reason": reason}


def _smc_confluence(curr_price, adr, ms_d, ms_h4, ict_result):
    """Return SMC bias + a 5-rule confluence check + a setup grade.

    Rules (each maps to a vault concept):
      1. Trend aligned D1=H4          → Market Structure
      2. OB + FVG point of interest   → Order Blocks
      3. Liquidity swept / IDM taken  → Liquidity Sweep
      4. Correct premium/discount half→ Premium and Discount
      5. Room to opposing liquidity   → Liquidity
    """
    trend_d = ms_d.get("trend", "NEUTRAL")
    trend_h4 = ms_h4.get("trend", "NEUTRAL")
    # Bias from the HTF (daily) trend; fall back to H4 when the daily is
    # ranging so the location/room checks still have a direction to test.
    # The "trend aligned" check below still keys off the real D1=H4 state.
    base = trend_d if trend_d in ("UP", "DOWN") else trend_h4
    bias = ("BULLISH" if base == "UP"
            else "BEARISH" if base == "DOWN" else "NEUTRAL")
    long_bias, short_bias = bias == "BULLISH", bias == "BEARISH"
    want = "BULL" if long_bias else "BEAR" if short_bias else None
    adr = adr if adr and adr > 0 else 1e-9

    checks = []

    def add(rule, ok, detail, concept):
        checks.append({"rule": rule, "pass": bool(ok),
                       "detail": detail, "concept": concept})

    # 1. Trend & HTF alignment
    aligned = trend_d in ("UP", "DOWN") and trend_d == trend_h4
    add("Trend aligned (D1 = H4)", aligned,
        f"D1 {trend_d} · H4 {trend_h4}", "Market Structure")

    # 2. Valid POI: a directional zone near price WITH an FVG (the OB rule)
    near = ict_result.get("all_near", [])
    has_fvg = len(ict_result.get("fvg", [])) > 0
    poi = next((z for z in near
                if z.get("dist", 1e18) <= adr
                and (want is None or z.get("dir") == want)), None)
    poi_ok = poi is not None and has_fvg
    add("OB + FVG point of interest", poi_ok,
        (f"{poi.get('type', 'zone')} in range + FVG" if poi_ok
         else "no OB/FVG confluence within 1 ATR"), "Order Blocks")

    # 3. Liquidity swept / inducement cleared
    runs = ict_result.get("liquidity_runs", {}) or {}
    sweep = next((s for s in runs.get("sweeps", [])
                  if s.get("bars_ago", 99) <= 10), None)
    idm = runs.get("idm")
    idm_taken = bool(idm and idm.get("taken"))
    swept_ok = sweep is not None or idm_taken
    add("Liquidity swept (inducement cleared)", swept_ok,
        (f"{sweep['side']} sweep {sweep['bars_ago']} bars ago" if sweep
         else "inducement taken" if idm_taken
         else "no recent sweep — inducement may be unswept"), "Liquidity Sweep")

    # 4. Premium / discount location (equilibrium = midpoint of swing range)
    s_hi = ms_d.get("swing_highs", [])
    s_lo = ms_d.get("swing_lows", [])
    pd_ok, loc = False, "insufficient structure"
    if s_hi and s_lo:
        hi = max(h["price"] for h in s_hi)
        lo = min(l["price"] for l in s_lo)
        if hi > lo:
            pct = (curr_price - lo) / (hi - lo) * 100.0
            in_discount = curr_price < (hi + lo) / 2.0
            loc = f"{pct:.0f}% of range ({'discount' if in_discount else 'premium'})"
            pd_ok = (long_bias and in_discount) or (short_bias and not in_discount)
    add("Correct premium/discount half", pd_ok, loc, "Premium and Discount")

    # 5. Room to the opposing liquidity pool (the target)
    liq = ict_result.get("liquidity", {}) or {}
    pool_list = liq.get("bsl", []) if long_bias else liq.get("ssl", []) if short_bias else []
    target = min(pool_list, key=lambda p: p.get("dist", 1e18), default=None)
    room_ok = target is not None and target.get("dist", 0) >= adr * 0.8
    add("Room to opposing liquidity", room_ok,
        (f"target {target['dist']:.4g} away" if target else "no clear target pool"),
        "Liquidity")

    score = sum(1 for c in checks if c["pass"])
    if bias == "NEUTRAL":
        grade = "no bias"
    elif score >= 5:
        grade = "A+ textbook"
    elif score == 4:
        grade = "valid"
    elif score == 3:
        grade = "developing"
    else:
        grade = "no setup"
    return {"bias": bias, "checks": checks, "score": score,
            "max": len(checks), "grade": grade}


def _action_from_score(score):
    """Map a -100..100 score to (action, emoji). Same thresholds as
    ai_decision_engine, so re-deriving after the SMC adjustment stays consistent."""
    if score >= 60:
        return "STRONG BUY", "🟢🟢"
    if score >= 30:
        return "BUY", "🟢"
    if score >= 10:
        return "LEAN BUY", "🟢"
    if score <= -60:
        return "STRONG SELL", "🔴🔴"
    if score <= -30:
        return "SELL", "🔴"
    if score <= -10:
        return "LEAN SELL", "🔴"
    return "WAIT", "⚪"


def _apply_smc_to_verdict(verdict, smc):
    """Fold the SMC confluence grade back into the decision verdict.

    * **Boost** — a strong setup (>=4/5) whose SMC bias *agrees* with the
      verdict direction multiplies the score up (×1.15 at 4/5, ×1.25 at 5/5).
    * **Contradiction penalty** — the SMC bias *opposes* the verdict → ×0.55,
      and the position size is knocked down one notch (never up — that would
      override the engine's news/session risk caps).
    * **No-support penalty** — a directional verdict with a 0–1/5 SMC read →
      ×0.85.

    The action and confidence are re-derived from the adjusted score, and the
    reason/penalty is recorded so the Signal panel explains the change.
    Mutates and returns ``verdict``; tags ``smc['applied_mult']``.
    """
    mult, note_kind, note = 1.0, None, None
    score = verdict.get("score", 0)
    checks = (smc or {}).get("checks", [])
    bias = (smc or {}).get("bias", "NEUTRAL")
    sc = (smc or {}).get("score", 0)
    v_dir = "BULL" if score > 0 else "BEAR" if score < 0 else "NEUTRAL"
    s_dir = "BULL" if bias == "BULLISH" else "BEAR" if bias == "BEARISH" else "NEUTRAL"

    if checks and v_dir != "NEUTRAL" and s_dir != "NEUTRAL":
        if v_dir == s_dir and sc >= 4:
            mult = 1.25 if sc >= 5 else 1.15
            note_kind = "reasons"
            note = f"✅ SMC {sc}/5 {smc.get('grade', '')} confirms → ×{mult}"
        elif v_dir != s_dir:
            mult = 0.55
            note_kind = "penalties"
            note = f"⛔ SMC bias {bias} contradicts the signal → ×{mult}"
        elif sc <= 1:
            mult = 0.85
            note_kind = "penalties"
            note = f"⚠️ no SMC support ({sc}/5) → ×{mult}"

    if mult != 1.0:
        new_score = max(-100, min(100, round(score * mult)))
        verdict["score"] = new_score
        verdict["action"], verdict["action_emoji"] = _action_from_score(new_score)
        verdict["confidence"] = min(99, int(abs(new_score) * 0.8
                                    + verdict.get("confluence_mult", 1.0) * 15))
        if mult < 0.6:  # direct contradiction → de-risk the size one notch
            ladder = ["SKIP", "QUARTER", "HALF", "FULL"]
            cur = verdict.get("size", "SKIP")
            if cur in ladder:
                verdict["size"] = ladder[max(0, ladder.index(cur) - 1)]
        if note:
            verdict.setdefault(note_kind, []).insert(0, note)

    verdict["smc_mult"] = round(mult, 2)
    if smc is not None:
        smc["applied_mult"] = round(mult, 2)
    return verdict


# ─── LIVE lower-only SMC overlay (P2.2) ──────────────────────────────────────
# _apply_smc_to_verdict above may BOOST a confirmed setup — acceptable for the
# read-only SG panel. The LIVE pipeline must never let SMC raise size/conviction
# above the news/session-capped verdict, so phase3 uses this strictly lower-only
# variant: the multiplier is a product of independent penalties, each <= 1.0, so
# the result can only de-rate an already-allowed, already-sized trade.

_SMC_CONTRADICT_MULT = 0.55   # SMC bias opposes the trade direction
_SMC_NO_SUPPORT_MULT = 0.85   # directional trade with a 0–1 / 5 SMC read
_SMC_DISARMED_MULT = 0.75     # DISARMED *with a directional bias* — trap-prone (P2.4)


def smc_live_derate(*, sized_lot, confidence, direction, smc, cascade=None):
    """Strictly lower-only SMC de-rate for the LIVE pipeline (P2.2).

    Returns ``(new_lot, new_confidence, note)``. Every branch multiplies by
    ``<= 1.0`` and the product is clamped to ``<= 1.0``, so the trade can only be
    REDUCED — never lifted above the upstream news/session hard caps. Agreement
    is a no-op (the boost arm of :func:`_apply_smc_to_verdict` is deliberately
    dropped here).

    Penalties (compounding):
      * SMC bias contradicts the trade direction       → ×0.55
      * directional trade with no SMC support (<= 1/5) → ×0.85
      * DISARMED *with a directional bias* (trap)       → ×0.75 (P2.4: a
        NEUTRAL-bias DISARMED is mere "no read", not a trap, so it is NOT
        penalized — penalizing it blanket-halved every trade)

    ``smc`` is the :func:`_smc_confluence` result; ``cascade`` the optional
    :func:`_cascade_state` result. Both empty → an identity no-op.
    """
    mult = 1.0
    notes = []
    checks = (smc or {}).get("checks", [])
    bias = (smc or {}).get("bias", "NEUTRAL")
    sc = (smc or {}).get("score", 0)
    v_dir = "BULL" if direction == "BUY" else "BEAR" if direction == "SELL" else "NEUTRAL"
    s_dir = "BULL" if bias == "BULLISH" else "BEAR" if bias == "BEARISH" else "NEUTRAL"

    if checks and v_dir != "NEUTRAL" and s_dir != "NEUTRAL":
        if v_dir != s_dir:
            mult *= _SMC_CONTRADICT_MULT
            notes.append(f"⛔ SMC {bias} contradicts {direction} → ×{_SMC_CONTRADICT_MULT}")
        elif sc <= 1:
            mult *= _SMC_NO_SUPPORT_MULT
            notes.append(f"⚠️ no SMC support ({sc}/5) → ×{_SMC_NO_SUPPORT_MULT}")

    # DISARMED conditioning (P2.4): penalize ONLY a *directional* DISARMED — the
    # SMC has a structural view but the setup to act on it is invalid (a trap:
    # right idea, no valid confirmation). A NEUTRAL-bias DISARMED is mere absence
    # of a read, not a trap, so it is left alone — penalizing it blanket-halved
    # every trade (cutting DD and return alike) instead of vetoing actual traps.
    if (cascade or {}).get("state") == "DISARMED" and s_dir != "NEUTRAL":
        mult *= _SMC_DISARMED_MULT
        notes.append(f"🛑 directional trap (DISARMED, {bias}) → ×{_SMC_DISARMED_MULT}")

    mult = min(mult, 1.0)   # invariant: lower-only, never a boost
    new_lot = round(sized_lot * mult, 2)
    new_confidence = min(int(confidence), int(round(confidence * mult)))
    note = "SMC: " + " | ".join(notes) if notes else ""
    return new_lot, new_confidence, note


# ─── Pure entrypoint ──────────────────────────────────────────────────────────


def compose_signal_from_frames(symbol, timeframe, df, df_d, df_h4, df_h1, df_w,
                               news, session, corr=None):
    """Assemble the full Signal Intelligence payload from pre-fetched frames.

    Pure: built DataFrames + resolved context in → JSON-ready dict out. The
    adapter (root ``signal_engine.py``) fetches every frame, resolves the news
    and session context, then calls this. Frames are assumed non-empty and
    ``tick_volume``-aliased — the adapter guarantees both (and short-circuits to
    the WAIT-with-note payload when there isn't enough history).

        df      : intraday DataFrame (the requested timeframe)
        df_d    : daily DataFrame (forming bar already excluded)
        df_h4   : H4 DataFrame, or None
        df_h1   : H1 DataFrame, or None
        df_w    : W1 DataFrame, or None
        news    : ``(news_status, news_msg, news_event)`` from check_news_filter()
        session : ``(sess_name, sess_active, sess_overlap)`` from _detect_session()
    """
    news_status, news_msg, news_event = news
    sess_name, sess_active, sess_overlap = session

    # Base computations (pivot, ADR, regime, Matrix, structure)
    piv = calc_pivot(df_d.iloc[-2])
    mr_ms = _mid_levels(piv)
    adr_val, adr_pctile = calc_adr(df_d)
    regime, vol_scale = detect_volatility_regime(adr_val, adr_pctile)
    mx = calc_matrix_probs_full(df_d, lookback=_LOOKBACK, vol_regime=regime)
    msteps = calc_matrix_steps_full(df_d, lookback=_LOOKBACK, vol_regime=regime)

    ms_d = detect_market_structure(df_d, n=5)
    ms_h4 = (detect_market_structure(df_h4, n=5)
             if df_h4 is not None and len(df_h4) >= 30 else ms_d)
    ms_h1 = (detect_market_structure(df_h1, n=5)
             if df_h1 is not None and len(df_h1) >= 30 else None)

    curr_price = float(df["close"].iloc[-1])
    p_up = int(mx.probs.get("pR1", 50))
    p_down = int(mx.probs.get("pS1", 50))

    # Computed once and reused for both their tool and their drill targets.
    vwap = _calc_vwap(df)
    try:
        vrvp = calc_vrvp(df, bins=24)
    except Exception:
        vrvp = {"total_vol": 0, "va_high": 0, "va_low": 0, "poc": 0}

    # ── Fib (D1 Major/Inter/Minor + W1, with real touch prob) + ICT ──────
    fib_levels = _build_fib(df_d, df_w, piv, mr_ms)
    ict_result = {}
    try:
        ict_result = ict_scan_all(
            df_h4 if df_h4 is not None else df_d,
            df_d, ms_h4, piv, mr_ms,
            fib_levels, curr_price, adr_val, vol_scale)
        ict_near = ict_result.get("all_near", [])
    except Exception:
        ict_near = []

    # Liquidity overrides structure (guide 32): downgrade a CHoCH that's really a
    # sweep into an unmitigated FVG/zone just beyond the broken level. Mutates ms_d
    # before the payload + confluence read it, so the UI and alerts inherit it.
    try:
        _choch_liquidity_veto(ms_d, ict_result, adr_val)
    except Exception:
        pass

    # ── Context (news, session, chase) ───────────────────────────────────
    live_pct = _live_pct_of_adr(df_d, curr_price, adr_val)

    # ── score_signal: legacy multi-factor + RSI ──────────────────────────
    (_sig_v1, _conf_v1, bull_v1, bear_v1, rsi_v, reasons_v1
     ) = score_signal(df, piv, mr_ms,
                      ms_d.get("trend", "NEUTRAL"), p_up)
    # RSI is NaN only for a perfectly flat close series (no gain and no loss
    # over the window) — vanishingly rare with real data, but a NaN would
    # poison _rsi_tool's clamp and the weighted_bull sum. Coerce to neutral.
    if not isinstance(rsi_v, (int, float)) or rsi_v != rsi_v:
        rsi_v = 50.0

    # ── Chart patterns (feed the Pattern scorecard slot + the payload) ────
    try:
        double_pattern = detect_double_top_bottom(df, adr=adr_val)
    except Exception:
        double_pattern = None
    try:
        wedge_pattern = detect_wedge_triangle(df, adr=adr_val)
    except Exception:
        wedge_pattern = None

    # ── Tool scorecard ──────────────────────────────────────────────────
    tool_scores = [
        _trend_h4(ms_h4),
        _mtf_trend(ms_h1, ms_h4, ms_d),
        _prob_hl(p_up, p_down),
        _vwap_tool(curr_price, vwap),
        _pivot_tool(curr_price, piv),
        _ict_tool(curr_price, ict_near),
        _pattern_tool(double_pattern, wedge_pattern),
        _vrvp_tool(curr_price, vrvp),
        _volume_tool(df),
        _td_tool(df_h4 if df_h4 is not None and len(df_h4) >= 50 else df),
        _fib_tool(curr_price, adr_val, fib_levels),
        _rsi_tool(rsi_v),
        _ma_tool(df),
        _reach_tool(live_pct),
        _session_tool(sess_name, sess_active, sess_overlap),
        _correlation_tool(corr, df_d),
    ]

    # ── Click-to-drill targets (item 4): price levels each tool maps to on
    # the chart. Tools without a meaningful chart annotation get none. ──
    _attach_drill_targets(tool_scores, piv, vwap, vrvp, fib_levels)

    total_weight = sum(t["weight"] for t in tool_scores) or 1
    weighted_bull = sum(t.get("bull_pct", 50) * t["weight"]
                        for t in tool_scores) / total_weight

    agreement = max(
        sum(1 for t in tool_scores if t.get("bull_pct", 50) > 55),
        sum(1 for t in tool_scores if t.get("bull_pct", 50) < 45),
    )
    stat_conf = int(agreement / len(tool_scores) * 100) if tool_scores else 0
    conf_grade = ("HIGH" if stat_conf >= 70
                  else "MED" if stat_conf >= 45 else "LOW")

    # ── SMC confluence (Phase 2): validate the live setup against the vault's
    # documented framework. Computed BEFORE the verdict so it can be folded in. ──
    try:
        smc = _smc_confluence(curr_price, adr_val, ms_d, ms_h4, ict_result)
    except Exception as e:
        smc = {"bias": "NEUTRAL", "checks": [], "score": 0, "max": 5,
               "grade": "n/a", "note": str(e)}

    # Auto-cascade trigger: the 5-rule confluence as a DISARMED/ARMED/TRIGGERED
    # state machine (the HTF-zone × LTF-sweep/break loop).
    try:
        cascade = _cascade_state(smc, ms_h4)
    except Exception:
        cascade = {"state": "DISARMED", "reason": "n/a"}

    # ── ai_decision_engine: 16-input composite verdict ──────────────────
    verdict = ai_decision_engine(
        tool_scores=tool_scores,
        weighted_bull=weighted_bull,
        news_status=news_status,
        vol_regime=regime,
        vol_scale=vol_scale,
        sess_active=sess_active,
        sess_overlap=sess_overlap,
        ms=ms_h4,
        live_pct=live_pct,
        gate_thr=_GATE_THR,
        trend_dir=ms_d.get("trend", "NEUTRAL"),
        conf_grade=conf_grade,
        curr_price=curr_price,
        d_piv=piv,
        mr_ms=mr_ms,
        atr_floor=adr_val * 0.5,
    )

    # Make the verdict SMC-aware: boost a confirmed setup, penalise a
    # contradicted one, re-derive action + confidence (see _apply_smc_to_verdict).
    _apply_smc_to_verdict(verdict, smc)

    # ── Narrators (quick edge + Thai one-liner) ─────────────────────────
    m_steps = {"up_r1r2": msteps.get("up_r1r2", 0),
               "dn_s1s2": msteps.get("dn_s1s2", 0)}
    edge_lines, magnet, magnet2 = gen_quick_edge(
        curr_price, piv, mr_ms, mx.probs, m_steps)
    one_liner = gen_one_line_summary(
        curr_price, piv, p_up, p_down,
        m_steps["up_r1r2"], m_steps["dn_s1s2"])

    # ── Stop-Hunt + Scenario/Battle (promoted GOLD AI PRO analytics) ─────
    # Wired as informational sections — they do NOT feed the 14-tool verdict,
    # so the composite score is unchanged. Mirrors the v4.2 wiring: the H4 ATR
    # drives the sweep thresholds, the D1 ATR the exec stop floor, ms_h4 is the
    # working structure.
    sh_df = df_h4 if (df_h4 is not None and len(df_h4) >= 20) else df
    try:
        atr_h4, _ = calc_atr_wilder(sh_df, 14)
    except Exception:
        atr_h4 = adr_val
    try:
        atr_d1, _ = calc_atr_wilder(df_d, 14)
    except Exception:
        atr_d1 = adr_val
    _lstop, _sstop, exec_atr_floor = calc_atr_stop(curr_price, atr_d1, 1.0)
    stop_hunt = calc_stop_hunt(sh_df, ms_h4, curr_price, piv, mr_ms, atr_h4)
    rr_guide = calc_exec_rr_guide(curr_price, piv, mr_ms, exec_atr_floor)
    scenario = build_scenario_plan(
        curr_price, piv, mr_ms, ms_d.get("trend", "NEUTRAL"), ms_h4,
        stop_hunt, rr_guide)

    return {
        "symbol": symbol, "timeframe": timeframe,
        "price": _round_price(curr_price, symbol),

        # ── Verdict (from ai_decision_engine) ──
        "signal":          verdict["action"],
        "score":           verdict["score"],
        "action_emoji":    verdict["action_emoji"],
        "confidence":      verdict["confidence"],
        "size":            verdict["size"],
        "timing":          verdict["timing"],
        "confluence_mult": verdict["confluence_mult"],
        "group_bias":      verdict["group_bias"],
        "bull_groups":     verdict["bull_groups"],
        "bear_groups":     verdict["bear_groups"],
        "reasons":         verdict["reasons"],
        "penalties":       verdict["penalties"],

        # ── Aggregate context ──
        "weighted_bull": round(weighted_bull, 1),
        "weighted_bear": round(100 - weighted_bull, 1),
        "stat_conf":     stat_conf,
        "conf_grade":    conf_grade,
        "regime":        regime,
        "vol_scale":     vol_scale,
        "news_status":   news_status,
        "news_msg":      news_msg,
        "news_event":    news_event,
        "sess_name":     sess_name,
        "sess_active":   sess_active,
        "sess_overlap":  sess_overlap,
        "live_pct":      round(live_pct, 1),

        # ── score_signal back-compat fields (still rendered by v1 panel) ──
        "bull":     int(bull_v1),
        "bear":     int(bear_v1),
        "rsi":      round(float(rsi_v), 1),
        "trend":    ms_d.get("trend", "NEUTRAL"),
        "pattern":  ms_d.get("pattern", "N/A"),
        "strength": int(ms_d.get("strength", 0)),
        "p_up":     p_up,
        "p_down":   p_down,
        "magnet":   magnet,
        "magnet2":  magnet2,
        "quick_edge": list(edge_lines),
        "one_liner":  one_liner,

        # ── SMC confluence validation (Phase 2 vault integration) ──
        "smc": smc,
        "double_pattern": double_pattern,
        "wedge_pattern": wedge_pattern,
        "cascade": cascade,

        # ── Stop-Hunt + Scenario/Battle sections (promoted GOLD AI PRO) ──
        "stop_hunt": stop_hunt,
        "rr_guide": rr_guide,
        "scenario": scenario,

        # ── Tool scorecard (rendered as the breakdown table) ──
        "tools": [{
            "name":     t["name"],
            "icon":     t["icon"],
            "bull_pct": round(t.get("bull_pct", 50), 1),
            "bias":     t["bias"],
            "weight":   t["weight"],
            "detail":   t["detail"],
            "drill":    t.get("drill", []),
        } for t in tool_scores],
    }
