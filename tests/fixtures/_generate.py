"""One-shot fixture generator for golden-value tests.

Run when:

  * Setting up the test suite for the first time.
  * You intentionally changed the math of a Quant function and want the
    new output to become the new golden baseline.

What it does:

  1. Fetches OHLCV via xtrade.engineering.mt5_client (H4 / D / W / M).
  2. Saves the raw OHLCV to ``tests/fixtures/ohlcv_{tf}.json``.
  3. Runs each target Quant function on the snapshot.
  4. Serializes outputs to ``tests/fixtures/expected_{module}.json``.

Test files then load both and assert match.

Usage::

    python -m tests.fixtures._generate          # regenerate everything
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from xtrade.config import DEFAULTS
from xtrade.engineering.mt5_client import (
    TF_MAP, get_daily_ohlcv, get_monthly_ohlcv, get_ohlcv, get_weekly_ohlcv,
)
from xtrade.quant.indicators import (
    calc_adr, calc_atr_wilder, calc_developing_pivot, calc_ma_system, calc_mr_ms,
    calc_pivot, calc_reach, calc_rw, calc_rw_status, calc_stochastic, calc_vr,
    calc_vwap, calc_vwap_direction, get_vwap_zone, get_winter_levels,
)
from xtrade.quant.probability import (
    calc_level_probs, calc_live_probs, calc_matrix_probs, calc_matrix_steps,
    calc_nearest_pivot, calc_prob_accuracy, calc_prob_hl, calc_step_count,
    calc_step_from_touch_probs, calc_step_probs, find_cz,
)
from xtrade.quant.signals import (
    build_scenario_plan, calc_anti_chase, calc_td_sequential, detect_market_mode,
    gen_one_line_summary, gen_quick_edge, generate_hint, get_chase_adaptive,
    get_context, map_confidence, scan_flow_setup, scan_sniper_setup, score_signal,
)
from xtrade.quant.smc import (
    build_stable_fib_table, calc_fib_touch_prob, calc_fib_zones,
    detect_market_structure, detect_trend, find_impulse_move, find_structure_swings,
)
from xtrade.quant.ict import (
    ict_detect_demand_supply, ict_detect_fvg, ict_detect_liquidity_levels,
    ict_detect_ob, ict_find_confluence, ict_scan_all,
)
from xtrade.quant.volume import analyze_volume_v2, calc_volume_all, calc_vrvp
from xtrade.quant.decision import ai_decision_engine


FIXTURES_DIR = Path(__file__).parent


# ─── Serialization helpers ────────────────────────────────────────────────────

def _df_to_json(df: pd.DataFrame) -> list:
    """DataFrame -> list of records. Times become ISO strings."""
    out = df.copy()
    if "time" in out.columns:
        out["time"] = out["time"].astype(str)
    return out.to_dict(orient="records")


def _round_recursive(obj, decimals=4):
    """Round floats inside arbitrary nested dict/list structure.

    Coerces numpy scalars to native Python types so JSON serialization
    doesn't fall through to `default=str` (which would turn np.True_ into
    the literal string "True" and break round-trip comparison).
    """
    # Numpy scalar coercion — must come before isinstance(float/int) so
    # numpy.bool_ doesn't get matched by isinstance(obj, int) (np.bool_
    # subclasses np.generic but not Python int).
    if isinstance(obj, np.bool_):
        return bool(obj)
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.floating):
        f = float(obj)
        return None if f != f else round(f, decimals)
    if isinstance(obj, float):
        if obj != obj:  # NaN
            return None
        return round(obj, decimals)
    if isinstance(obj, dict):
        return {k: _round_recursive(v, decimals) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_round_recursive(v, decimals) for v in obj]
    return obj


def _save_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, default=str)


def _ma_system_payload(ma_system: dict) -> dict:
    """Project calc_ma_system output to a JSON-friendly summary (int dict keys
    become strings, tuples flatten to lists).
    """
    return {
        "alignment": ma_system.get("alignment"),
        "ma_signal": ma_system.get("ma_signal"),
        "ma_bull_pct": ma_system.get("ma_bull_pct"),
        "cross_type": ma_system.get("cross_type"),
        "ribbon_strength": ma_system.get("ribbon_strength"),
        "ribbon_width": ma_system.get("ribbon_width"),
        "ribbon_pct": ma_system.get("ribbon_pct"),
        "bull_count": ma_system.get("bull_count"),
        "bear_count": ma_system.get("bear_count"),
        "above_ema50": ma_system.get("above_ema50"),
        "above_ema200": ma_system.get("above_ema200"),
        "above_sma200": ma_system.get("above_sma200"),
        "ema_values": {str(p): ma_system["emas"][p]["value"]
                       for p in [9, 21, 50, 200] if p in ma_system.get("emas", {})},
        "sma_values": {str(p): ma_system["smas"][p]["value"]
                       for p in [20, 50, 100, 200] if p in ma_system.get("smas", {})},
        "nearest_support_name": ma_system["nearest_support"][0] if ma_system.get("nearest_support") else None,
        "nearest_resist_name":  ma_system["nearest_resist"][0]  if ma_system.get("nearest_resist")  else None,
    }


def _vrvp_payload(vrvp: dict) -> dict:
    """Summarize calc_vrvp output (skip the per-bin volume array)."""
    return {
        "n_bins": len(vrvp.get("bins", [])),
        "poc": vrvp.get("poc"),
        "poc_vol": vrvp.get("poc_vol"),
        "va_high": vrvp.get("va_high"),
        "va_low": vrvp.get("va_low"),
        "n_hvn": len(vrvp.get("hvn", [])),
        "n_lvn": len(vrvp.get("lvn", [])),
        "total_vol": vrvp.get("total_vol"),
    }


def _vol_all_payload(df) -> dict:
    """Summarize the last row of calc_volume_all output."""
    last = df.iloc[-1]
    def _safe_float(v):
        try:
            f = float(v)
            return None if f != f else f
        except Exception:
            return None
    return {
        "cum_delta": _safe_float(last.get("cum_delta")),
        "obv": _safe_float(last.get("obv")),
        "obv_ema": _safe_float(last.get("obv_ema")),
        "vol_ratio": _safe_float(last.get("vol_ratio")),
        "vol_spike": bool(last.get("vol_spike", False)),
        "mfi": _safe_float(last.get("mfi")),
        "cmf": _safe_float(last.get("cmf")),
        "delta_momentum": _safe_float(last.get("delta_momentum")),
        "streak": int(last.get("streak", 0)),
        "exhaustion": int(last.get("exhaustion", 0)),
    }


def _td_payload(td: dict) -> dict:
    """Trim TD output (skip bar_setup array)."""
    return {k: v for k, v in td.items() if k != "bar_setup"}


def _fib_table_payload(merged: list, swing_info: dict) -> dict:
    """Summarize build_stable_fib_table output."""
    top3 = merged[:3] if merged else []
    return {
        "n_merged": len(merged),
        "trend_align": swing_info.get("trend_align"),
        "d1_dir": swing_info.get("d1", {}).get("dir"),
        "w1_dir": swing_info.get("w1", {}).get("dir"),
        "top_3": [{
            "label": z.get("label"),
            "price": z.get("price"),
            "stars": z.get("stars"),
            "type": z.get("type"),
        } for z in top3],
    }


# ─── Fixture data ────────────────────────────────────────────────────────────

def fetch_snapshot(symbol: str = None) -> dict:
    """Fetch OHLCV for H4/D/W/M and save raw fixtures."""
    symbol = symbol or DEFAULTS.symbol
    print(f"Fetching OHLCV snapshot for {symbol}...")

    df_h4 = get_ohlcv(symbol, TF_MAP["H4"], 600)
    df_d = get_daily_ohlcv(symbol, 300)
    df_w = get_weekly_ohlcv(symbol, 60)
    df_m = get_monthly_ohlcv(symbol, 36)

    if any(df is None for df in (df_h4, df_d, df_w, df_m)):
        raise RuntimeError("Failed to fetch one or more timeframes from MT5")

    # MT5 returns tick_volume as uint64. Cast to int64 so calc_volume_all's
    # (bull_vol - bear_vol) doesn't underflow when bear > bull — which would
    # produce absurd values like -2.3e+19 in delta_momentum. After JSON
    # round-trip the data loads as int64 anyway, so casting here keeps the
    # fixture and the test seeing the same dtype.
    for df in (df_h4, df_d, df_w, df_m):
        if "tick_volume" in df.columns:
            df["tick_volume"] = df["tick_volume"].astype("int64")

    print(f"  H4: {len(df_h4)} bars   D: {len(df_d)} bars   W: {len(df_w)} bars   M: {len(df_m)} bars")

    _save_json(FIXTURES_DIR / "ohlcv_h4.json", _df_to_json(df_h4))
    _save_json(FIXTURES_DIR / "ohlcv_d.json", _df_to_json(df_d))
    _save_json(FIXTURES_DIR / "ohlcv_w.json", _df_to_json(df_w))
    _save_json(FIXTURES_DIR / "ohlcv_m.json", _df_to_json(df_m))

    return {"symbol": symbol, "df_h4": df_h4, "df_d": df_d, "df_w": df_w, "df_m": df_m}


# ─── Expected outputs ─────────────────────────────────────────────────────────

def compute_expected_indicators(snap: dict) -> dict:
    df_h4, df_d, df_w, df_m = snap["df_h4"], snap["df_d"], snap["df_w"], snap["df_m"]
    yest = df_d.iloc[-2]
    piv = calc_pivot(yest)
    mr_ms = calc_mr_ms(piv)
    adr, adr_pctile = calc_adr(df_d, 5)
    atr_val, _ = calc_atr_wilder(df_h4, 14)
    atr_d1, _ = calc_atr_wilder(df_d, 14)
    cl_pct, ur_pct, lr_pct = calc_reach(df_d, adr)
    stoch = calc_stochastic(df_h4)
    vwap_v, vwap_delta, b1u, b1d, b2u, b2d = calc_vwap(df_h4)
    vr = calc_vr(df_d, adr)
    rw = calc_rw(df_d, 250)

    # NEW:
    dev_piv, dev_delta_p = calc_developing_pivot(df_d)
    winter = get_winter_levels(df_d, df_w, df_m)
    ma_system = calc_ma_system(df_h4)
    vwap_zone = get_vwap_zone(vwap_v, piv, mr_ms)
    vwap_dir, vwap_dir_delta = calc_vwap_direction(df_h4, n=5)
    rw_status = calc_rw_status(vr)

    return _round_recursive({
        "calc_pivot": piv,
        "calc_mr_ms": mr_ms,
        "calc_adr": {"adr": adr, "pctile": adr_pctile},
        "calc_atr_wilder_h4": atr_val,
        "calc_atr_wilder_d1": atr_d1,
        "calc_reach": {"cl_pct": cl_pct, "ur_pct": ur_pct, "lr_pct": lr_pct},
        "calc_stochastic": stoch,
        "calc_vwap": {"v": vwap_v, "delta": vwap_delta, "b1u": b1u, "b1d": b1d, "b2u": b2u, "b2d": b2d},
        "calc_vr": vr,
        "calc_rw": rw,
        "calc_developing_pivot": {"dev_piv": dev_piv, "delta_p": dev_delta_p},
        "get_winter_levels": winter,
        "calc_ma_system": _ma_system_payload(ma_system),
        "get_vwap_zone": vwap_zone,
        "calc_vwap_direction": {"direction": vwap_dir, "delta": vwap_dir_delta},
        "calc_rw_status": rw_status,
    })


def compute_expected_probability(snap: dict) -> dict:
    df_d = snap["df_d"]; df_w = snap["df_w"]; df_m = snap["df_m"]
    df_h4 = snap["df_h4"]
    yest = df_d.iloc[-2]
    piv = calc_pivot(yest)
    mr_ms = calc_mr_ms(piv)
    adr, _ = calc_adr(df_d, 5)
    p_up, p_down, bias = calc_prob_hl(df_d, 250, adr)
    probs, counts, eligible, total = calc_level_probs(df_d, piv, mr_ms, 250, 1.0, 5)
    steps = calc_step_probs(df_d, piv, 250, 1.0, 5)
    winter = {"D": piv, "W": calc_pivot(df_w.iloc[-2]), "M": calc_pivot(df_m.iloc[-2])}
    cz = find_cz(winter, 6.0)

    # NEW:
    accuracy = calc_prob_accuracy(probs, counts, eligible)
    step_from_touch = calc_step_from_touch_probs(probs)
    mx_probs, mx_counts, mx_eligible, mx_total = calc_matrix_probs(df_d, piv, mr_ms, 250)
    mx_steps = calc_matrix_steps(df_d, piv, 250)
    curr_price = round(float(df_h4["close"].iloc[-1]), 2)
    yest_close = float(df_d.iloc[-2]["close"])
    u_step, d_step = calc_step_count(curr_price, piv, mr_ms, yest_close)
    nearest_name, nearest_dist = calc_nearest_pivot(curr_price, piv, mr_ms)
    live_probs = calc_live_probs(curr_price, piv, mr_ms, probs, adr)

    # Summarize accuracy (it has a long threshold_table)
    accuracy_payload = {
        "winner": accuracy.get("winner"),
        "avg_up": accuracy.get("avg_up"),
        "avg_dn": accuracy.get("avg_dn"),
        "eligible": accuracy.get("eligible"),
        "n_threshold_rows": len(accuracy.get("threshold_table", [])),
        "n_win_levels": len(accuracy.get("win_levels", [])),
        "best_threshold_thr": (accuracy.get("best_threshold") or {}).get("thr"),
    }

    return _round_recursive({
        "calc_prob_hl": {"p_up": p_up, "p_down": p_down, "bias": bias},
        "calc_level_probs": {"probs": probs, "counts": counts,
                              "eligible": eligible, "total": total},
        "calc_step_probs": steps,
        "find_cz": cz,
        "calc_prob_accuracy": accuracy_payload,
        "calc_step_from_touch_probs": step_from_touch,
        "calc_matrix_probs": {"probs": mx_probs, "counts": mx_counts,
                                "eligible": mx_eligible, "total": mx_total},
        "calc_matrix_steps": mx_steps,
        "calc_step_count": {"u_step": u_step, "d_step": d_step,
                              "curr_price": curr_price, "yest_close": yest_close},
        "calc_nearest_pivot": {"name": nearest_name, "dist": nearest_dist},
        "calc_live_probs": live_probs,
    })


def compute_expected_smc(snap: dict) -> dict:
    df_h4 = snap["df_h4"]
    df_d = snap["df_d"]
    df_w = snap["df_w"]
    f_highs, f_lows, direction, sh, sl = find_structure_swings(df_h4, lookback=200, fractal_n=5)
    imp_h, imp_l, valid = find_impulse_move(f_highs, f_lows, direction)
    fib_ret, fib_ext = calc_fib_zones(imp_h, imp_l, direction)
    ms = detect_market_structure(df_h4, n=20)
    trend, pattern = detect_trend(df_h4, n=20)

    def _trim_swings(swings):
        return [{"idx": s["idx"], "price": s["price"], "label": s.get("label")}
                for s in swings[-4:]]

    # NEW:
    fib_touch = calc_fib_touch_prob(
        df_d, fib_ret, direction, sh, sl, lookback=250, adr_cv=1.0, adr_base=5,
    )
    yest = df_d.iloc[-2]
    d_piv = calc_pivot(yest)
    mr_ms = calc_mr_ms(d_piv)
    merged, swing_info = build_stable_fib_table(df_d, df_w, df_d, d_piv, mr_ms,
                                                  lookback=250, adr_cv=1.0,
                                                  adr_base=5, cz_thr=6.0)

    return _round_recursive({
        "find_structure_swings": {
            "direction": direction, "swing_high": sh, "swing_low": sl,
            "n_highs": len(f_highs), "n_lows": len(f_lows),
            "last_4_highs": _trim_swings(f_highs),
            "last_4_lows": _trim_swings(f_lows),
        },
        "find_impulse_move": {"impulse_high": imp_h, "impulse_low": imp_l, "valid": valid},
        "calc_fib_zones": {
            "n_retrace": len(fib_ret), "n_extensions": len(fib_ext),
            "golden_zone_prices": [z["price"] for z in fib_ret if z.get("zone_name") == "GOLDEN"],
        },
        "detect_market_structure": {
            "trend": ms["trend"], "pattern": ms["pattern"],
            "bos_count": ms["bos_count"], "bos_dir": ms["bos_dir"],
            "choch": ms["choch"], "phase": ms["phase"],
            "strength": ms["strength"],
        },
        "detect_trend": {"trend": trend, "pattern": pattern},
        "calc_fib_touch_prob": fib_touch,
        "build_stable_fib_table": _fib_table_payload(merged, swing_info),
    })


def compute_expected_ict(snap: dict) -> dict:
    df_h4 = snap["df_h4"]
    df_d = snap["df_d"]
    ms_h4 = detect_market_structure(df_h4, n=20)
    ms_d1 = detect_market_structure(df_d, n=10)

    fvg = ict_detect_fvg(df_h4, scan_bars=50)
    ob = ict_detect_ob(df_h4, scan_bars=40)
    ds = ict_detect_demand_supply(df_h4, ms_h4, scan_bars=50)
    liquidity = ict_detect_liquidity_levels(df_h4, ms_h4, scan_bars=80)

    # Confluence: feed it the ICT zones + pivots + (empty) fib levels
    yest = df_d.iloc[-2]
    d_piv = calc_pivot(yest)
    mr_ms = calc_mr_ms(d_piv)
    adr, _ = calc_adr(df_d, 5)
    confluenced = ict_find_confluence(list(fvg) + list(ob), d_piv, mr_ms, [], threshold=15)

    # Full scan
    curr_price = round(float(df_h4["close"].iloc[-1]), 2)
    scan = ict_scan_all(df_h4, df_d, ms_h4, d_piv, mr_ms, [], curr_price, adr)

    return _round_recursive({
        "ict_detect_fvg": {
            "n": len(fvg),
            "n_bull": sum(1 for f in fvg if f.get("dir") == "BULL"),
            "n_bear": sum(1 for f in fvg if f.get("dir") == "BEAR"),
            "n_filled": sum(1 for f in fvg if f.get("filled")),
            "nearest_dist": fvg[0]["dist"] if fvg else None,
        },
        "ict_detect_ob": {
            "n": len(ob),
            "n_bull": sum(1 for f in ob if f.get("dir") == "BULL"),
            "n_bear": sum(1 for f in ob if f.get("dir") == "BEAR"),
            "n_mitigated": sum(1 for f in ob if f.get("mitigated")),
        },
        "ict_detect_demand_supply": {
            "n": len(ds),
            "n_demand": sum(1 for f in ds if f.get("type") == "DEMAND"),
            "n_supply": sum(1 for f in ds if f.get("type") == "SUPPLY"),
        },
        "ict_find_confluence": {
            "n_zones": len(confluenced),
            "total_conf_matches": sum(len(z.get("confluence", [])) for z in confluenced),
        },
        "ict_detect_liquidity_levels": {
            "n_bsl": len(liquidity["bsl"]), "n_ssl": len(liquidity["ssl"]),
            "n_eqh": len(liquidity["eqh"]), "n_eql": len(liquidity["eql"]),
        },
        "ict_scan_all": {
            "n_fvg": len(scan["fvg"]), "n_ifvg": len(scan["ifvg"]),
            "n_ob": len(scan["ob"]),
            "n_demand": len(scan["demand"]), "n_supply": len(scan["supply"]),
            "n_near": len(scan["all_near"]),
            "has_liquidity": "liquidity" in scan,
        },
    })


def compute_expected_volume(snap: dict) -> dict:
    df_h4 = snap["df_h4"]
    df_d = snap["df_d"]

    vrvp = calc_vrvp(df_h4, bins=24)
    df_vol = calc_volume_all(df_h4)
    av = analyze_volume_v2(df_vol, mfi_overbought=80, mfi_oversold=20)

    # Trim analyze_volume_v2 output: drop the per-tool 'scores' dict (would
    # explode if Quant changes the score weights). Drop 'signals' too — those
    # are human-readable strings that include floating-point formatting.
    av_payload = {k: v for k, v in av.items() if k not in ("scores", "signals")}

    return _round_recursive({
        "calc_vrvp": _vrvp_payload(vrvp),
        "calc_volume_all_last_row": _vol_all_payload(df_vol),
        "analyze_volume_v2": av_payload,
    })


def compute_expected_signals(snap: dict) -> dict:
    df_h4 = snap["df_h4"]
    yest = snap["df_d"].iloc[-2]
    piv = calc_pivot(yest)
    mr_ms = calc_mr_ms(piv)
    adr, _ = calc_adr(snap["df_d"], 5)
    p_up, p_down, _ = calc_prob_hl(snap["df_d"], 250, adr)
    ms = detect_market_structure(df_h4, n=20)

    sig, conf, bull, bear, rsi, reasons = score_signal(df_h4, piv, mr_ms, ms["trend"], p_up)
    hint_action, hint_text = generate_hint(sig, ms["trend"], p_up, p_down, conf,
                                              reach_live=0.0, gate_thr=50)
    ctx = get_context(df_h4["close"].iloc[-1], piv, mr_ms, ms["trend"])
    anti = calc_anti_chase(piv, 0.2)

    # NEW: simple deterministic
    m_probs, _, _, _ = calc_matrix_probs(snap["df_d"], piv, mr_ms, 250)
    m_steps = calc_matrix_steps(snap["df_d"], piv, 250)
    curr_price = round(float(df_h4["close"].iloc[-1]), 2)
    quick_edge_lines, magnet1, magnet2 = gen_quick_edge(curr_price, piv, mr_ms, m_probs, m_steps)
    summary_line = gen_one_line_summary(curr_price, piv, p_up, p_down,
                                          m_steps.get("up_r1r2", 0), m_steps.get("dn_s1s2", 0))
    map_high = map_confidence(80)
    map_med = map_confidence(60)
    map_low = map_confidence(30)
    chase_on, adaptive_on = get_chase_adaptive(50, 1.0)
    td = calc_td_sequential(df_h4, compare_period=4)

    # detect_market_mode / scan_sniper_setup / scan_flow_setup need composed
    # inputs. Use a frozen synthetic ms + frozen fib_levels + zone data so the
    # test is broker-independent.
    syn_ms = {"trend": "UP", "pattern": "HH/HL",
              "phase": "IMPULSE", "bos_count": 3, "bos_dir": "BULL",
              "strength": 75, "choch": False, "swing_highs": [], "swing_lows": []}
    market_mode = detect_market_mode(
        syn_ms, "NORMAL", "London", True, 55,
        "UP", "HH/HL", curr_price, piv,
    )

    syn_fib_levels = [
        {"ratio": 0.618, "label": "61.8%", "price": curr_price - 5,
         "zone_high": curr_price - 4, "zone_low": curr_price - 6,
         "zone_name": "GOLDEN", "type": "Retrace", "stars": 3},
        {"ratio": 0.382, "label": "38.2%", "price": curr_price - 2,
         "zone_high": curr_price - 1, "zone_low": curr_price - 3,
         "zone_name": "SHALLOW", "type": "Retrace", "stars": 2},
    ]
    syn_ict = {"all_near": []}
    sniper = scan_sniper_setup(df_h4, syn_ms, syn_fib_levels, syn_ict, curr_price, atr_val=10.0)
    flow = scan_flow_setup(df_h4, syn_ms, syn_fib_levels, curr_price, atr_val=10.0)

    syn_stop_hunt = {"score": 50, "mode": "PREPARE", "ref": "MS1-P", "detail": "test",
                     "fade_target": piv["P"], "above_pivot": True, "lq": 30, "h": 10,
                     "r": 10, "c": 3}
    syn_rr = {"entry": curr_price, "long_stop": curr_price - 10, "short_stop": curr_price + 10,
              "dist_l": 10, "dist_s": 10, "rr_l_r1": 1.5, "rr_s_s1": 1.2,
              "delta_r2": 20, "delta_s2": 18}
    scenario = build_scenario_plan(curr_price, piv, mr_ms, "UP", syn_ms,
                                     syn_stop_hunt, syn_rr)

    # Sniper/flow can return None
    def _summarize_setup(s):
        if s is None: return None
        return {"ready": s.get("ready"), "status": s.get("status"),
                "passed": s.get("passed"), "bias": s.get("bias"), "rr": s.get("rr")}

    return _round_recursive({
        "score_signal": {"sig": sig, "conf": conf, "bull": bull, "bear": bear, "rsi": rsi},
        "generate_hint": {"action": hint_action},
        "get_context_truthy": bool(ctx),
        "calc_anti_chase": {"buf_r2": anti[0], "buf_s2": anti[1],
                             "delta_r2": anti[2], "delta_s2": anti[3]},
        "gen_quick_edge": {"n_lines": len(quick_edge_lines),
                            "magnet1": magnet1, "magnet2": magnet2},
        "gen_one_line_summary_truthy": bool(summary_line),
        "map_confidence": {"high80": map_high, "med60": map_med, "low30": map_low},
        "get_chase_adaptive": {"chase_on": chase_on, "adaptive_on": adaptive_on},
        "calc_td_sequential": _td_payload(td),
        "detect_market_mode": {
            "mode": market_mode["mode"], "total_score": market_mode["total_score"],
            "max_score": market_mode["max_score"], "bias": market_mode["bias"],
            "fib_zone": market_mode["fib_zone"],
            "scores": market_mode["scores"],
        },
        "scan_sniper_setup": _summarize_setup(sniper),
        "scan_flow_setup": _summarize_setup(flow),
        "build_scenario_plan": {
            "battle_bias": scenario["battle_bias"],
            "above_pivot": scenario["above_pivot"],
            "a_n_targets": len(scenario["a"]["targets"]),
            "b_n_targets": len(scenario["b"]["targets"]),
            "c_range_truthy": bool(scenario["c"]["range"]),
        },
    })


def compute_expected_decision() -> dict:
    """ai_decision_engine has many inputs — use a frozen synthetic input set."""
    tool_scores = [
        {"name": "Trend H4",    "bias": "BULL",    "weight": 3, "bull_pct": 65, "icon": "T", "detail": "trend"},
        {"name": "MTF Trend",   "bias": "BULL",    "weight": 3, "bull_pct": 60, "icon": "M", "detail": "mtf"},
        {"name": "Prob H/L",    "bias": "NEUTRAL", "weight": 2, "bull_pct": 55, "icon": "P", "detail": "prob"},
        {"name": "VWAP",        "bias": "BULL",    "weight": 2, "bull_pct": 58, "icon": "V", "detail": "vwap"},
        {"name": "Pivot",       "bias": "BULL",    "weight": 2, "bull_pct": 62, "icon": "Y", "detail": "pivot"},
        {"name": "ICT Zones",   "bias": "BULL",    "weight": 3, "bull_pct": 70, "icon": "I", "detail": "ict"},
        {"name": "VRVP",        "bias": "NEUTRAL", "weight": 2, "bull_pct": 50, "icon": "R", "detail": "vrvp"},
        {"name": "Volume",      "bias": "BULL",    "weight": 3, "bull_pct": 72, "icon": "Vo","detail": "vol"},
        {"name": "TD Sequential","bias":"NEUTRAL", "weight": 2, "bull_pct": 50, "icon": "D", "detail": "td"},
        {"name": "Fib D1+W1",   "bias": "BULL",    "weight": 3, "bull_pct": 60, "icon": "F", "detail": "fib"},
    ]
    result = ai_decision_engine(
        tool_scores=tool_scores,
        weighted_bull=62.0,
        news_status="CLEAR", vol_regime="NORMAL", vol_scale=1.0,
        sess_active=True, sess_overlap=False,
        ms={"phase": "IMPULSE", "bos_count": 3, "bos_dir": "BULL", "choch": False},
        live_pct=20.0, gate_thr=50,
        trend_dir="UP", conf_grade="HIGH",
        curr_price=4500.0,
        d_piv={"P": 4500, "R1": 4520, "R2": 4540, "R3": 4560, "S1": 4480, "S2": 4460, "S3": 4440},
        mr_ms={"MR1": 4510, "MR2": 4530, "MR3": 4550, "MS1": 4490, "MS2": 4470, "MS3": 4450},
        atr_floor=15.0,
    )
    trimmed = {k: v for k, v in result.items() if k != "reasons"}
    return _round_recursive(trimmed)


# ─── Driver ──────────────────────────────────────────────────────────────────

def regenerate():
    snap = fetch_snapshot()

    print("Computing expected indicator outputs...")
    _save_json(FIXTURES_DIR / "expected_indicators.json", compute_expected_indicators(snap))

    print("Computing expected probability outputs...")
    _save_json(FIXTURES_DIR / "expected_probability.json", compute_expected_probability(snap))

    print("Computing expected SMC outputs...")
    _save_json(FIXTURES_DIR / "expected_smc.json", compute_expected_smc(snap))

    print("Computing expected ICT outputs...")
    _save_json(FIXTURES_DIR / "expected_ict.json", compute_expected_ict(snap))

    print("Computing expected volume outputs...")
    _save_json(FIXTURES_DIR / "expected_volume.json", compute_expected_volume(snap))

    print("Computing expected signal outputs...")
    _save_json(FIXTURES_DIR / "expected_signals.json", compute_expected_signals(snap))

    print("Computing expected decision output (synthetic input)...")
    _save_json(FIXTURES_DIR / "expected_decision.json", compute_expected_decision())

    print(f"\nFixtures written to {FIXTURES_DIR}")


if __name__ == "__main__":
    sys.exit(regenerate() or 0)
