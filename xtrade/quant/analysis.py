"""Unified market-analysis engine — the single source of truth (Phase 3, Thrust 1).

Before this module there were two divergent analysis paths:

* ``app.py`` computed a *rich* inline analysis (~70 values: winter pivots,
  probabilities, the probability matrix, market structure, Fib, ICT, TD
  Sequential, the MA system, VRVP, market mode, sniper/flow scans, stop-hunt,
  RR guide, scenario plan, …) and rendered ~30 panels from it.
* ``workflow.pipeline.phase2_alpha_research`` computed a *leaner* approximation
  (pivot + ADR + structure + score_signal + generate_hint) for automation.

They drifted by construction — different pivot source, different trend input,
different reach. :func:`analyze` collapses both onto one engine: the dashboard
renders its panels from the :class:`Analysis` it returns, and the pipeline
derives its ``Signals`` from the same object. One edge, computed once.

Design
------
* **Pure & broker-agnostic.** ``analyze`` takes pandas DataFrames (fetched by
  whatever :class:`~xtrade.engineering.datasource.DataSource` the caller uses)
  plus a :class:`~xtrade.config.Settings`, and returns a plain dataclass. It
  imports no Streamlit, no MetaTrader5, no UI. It runs on fixtures with no
  broker — see ``tests/quant/test_analysis.py``.
* **Injected broker extras.** The three computations that need a live
  multi-timeframe broker fetch (``mtf_trend``, ``td_multi_tf``) or an intraday
  feed (``df_m15`` for the sniper/flow scan) are passed *in*, so the engine
  itself never reaches for the network. The dashboard supplies them live; tests
  and the pipeline leave them ``None``.
* **Zero math drift.** Every call below mirrors the legacy ``app.py`` analysis
  block exactly (same function, same arguments, same order). Account reporting
  (trade stats, MT5 deal history) and UI legend strings are deliberately *not*
  here — they are presentation/reporting, not the market edge.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

import pandas as pd

from xtrade.config import DEFAULTS, Settings
from xtrade.quant.indicators import (
    get_winter_levels, calc_developing_pivot, calc_mr_ms,
    calc_adr, calc_atr_wilder, calc_vwap, get_vwap_zone, calc_reach,
    calc_vwap_direction, calc_vr, calc_rw, calc_rw_status, calc_ma_system,
)
from xtrade.quant.probability import (
    find_cz, calc_level_probs, calc_step_probs, calc_step_from_touch_probs,
    calc_prob_hl, calc_matrix_probs, calc_matrix_steps,
    calc_step_count, calc_nearest_pivot, calc_live_probs,
)
from xtrade.quant.smc import (
    build_stable_fib_table, detect_trend, detect_market_structure,
)
from xtrade.quant.ict import ict_scan_all
from xtrade.quant.volume import calc_vrvp
from xtrade.quant.signals import (
    score_signal, generate_hint, get_context, calc_anti_chase,
    calc_td_sequential, map_confidence, get_chase_adaptive,
    detect_market_mode, scan_sniper_setup, scan_flow_setup, build_scenario_plan,
)
from xtrade.risk.stops import calc_atr_stop, calc_stop_hunt, calc_exec_rr_guide
from xtrade.risk.regime import detect_volatility_regime
from xtrade.risk.news_filter import check_news_filter
from xtrade.risk.sizing import lot_size_calc
from xtrade import symbols
from xtrade.portfolio.session import calc_session_status, calc_time_status


@dataclass
class Analysis:
    """Everything the dashboard renders and the pipeline decides on.

    A flat container — panels and ``phase2`` read fields off it instead of
    recomputing. Fields mirror the legacy ``app.py`` analysis block 1:1.
    """
    # ── Source frames (carried so panels can be pure renderers) ──────────────
    df_h4: Any
    df_d: Any
    df_w: Any
    df_m: Any
    df_d_prob: Any
    df_m15: Any = None

    # ── Price / pivots ───────────────────────────────────────────────────────
    curr_price: float = 0.0
    winter: Any = None
    d_piv: Any = None
    mr_ms: Any = None
    dev_piv: Any = None
    dev_delta_p: Any = None
    dev_mr_ms: Any = None

    # ── Range / volatility ───────────────────────────────────────────────────
    adr: float = 0.0
    adr_pctile: float = 0.0
    atr_val: float = 0.0
    atr_d1_val: float = 0.0
    vr_val: Any = None
    rw_val: Any = None
    rw_status: Any = None
    vol_regime: str = ""
    vol_scale: float = 1.0

    # ── VWAP ─────────────────────────────────────────────────────────────────
    vwap_price: Any = None
    vwap_delta: Any = None
    vwap_b1u: Any = None
    vwap_b1d: Any = None
    vwap_b2u: Any = None
    vwap_b2d: Any = None
    vwap_zone: Any = None
    vwap_dir: Any = None
    vwap_dir_delta: Any = None

    # ── Confluence zones / stops / anti-chase ────────────────────────────────
    cz_list: Any = None
    long_stop: float = 0.0
    short_stop: float = 0.0
    atr_floor: float = 0.0
    buf_r2: Any = None
    buf_s2: Any = None
    delta_r2: Any = None
    delta_s2: Any = None

    # ── Reach ────────────────────────────────────────────────────────────────
    cl_pct: Any = None
    used_pct: Any = None
    live_pct: Any = None

    # ── Probabilities (live/CV mode) ─────────────────────────────────────────
    probs: Any = None
    prob_counts: Any = None
    prob_eligible: Any = None
    prob_total: Any = None
    step_probs_rolling: Any = None
    step_probs_touch: Any = None
    p_up: Any = None
    p_down: Any = None
    bias: Any = None
    live_probs: Any = None

    # ── Probability matrix (static mode) ─────────────────────────────────────
    mx_probs: Any = None
    mx_counts: Any = None
    mx_eligible: Any = None
    mx_total: Any = None
    mx_steps: Any = None
    mx_step_touch: Any = None
    mx_up: Any = None
    mx_down: Any = None
    mx_bias: Any = None

    # ── Trend / structure ────────────────────────────────────────────────────
    trend_dir: Any = None
    trend_pat: Any = None
    ms: Any = None
    mtf_data: Any = None

    # ── Signal / hint ────────────────────────────────────────────────────────
    signal: str = "WAIT"
    confidence: int = 0
    bull_sc: int = 0
    bear_sc: int = 0
    rsi_v: float = 0.0
    reasons: Any = None
    hint: str = ""
    hint_detail: str = ""
    conf_label: Any = None
    context_str: str = ""

    # ── ATLAS extras (steps / nearest / sessions / time / news / flags) ──────
    sess_active: Any = None
    sess_overlap: Any = None
    sess_name: Any = None
    sess_tag: str = "N"
    yest_close: Any = None
    u_step: Any = None
    d_step: Any = None
    near_name: Any = None
    near_dist: Any = None
    time_status: Any = None
    news_status: str = ""
    news_msg: str = ""
    news_event: Any = None
    chase_on: Any = None
    adaptive_on: Any = None
    entry_ref: float = 0.0

    # ── Fib / TD / MA / ICT / VRVP ───────────────────────────────────────────
    fib_levels: Any = None
    fib_swings: Any = None
    td_h4: Any = None
    td_mtf: Any = None
    ma_sys: Any = None
    ict_zones: Any = None
    vrvp: Any = None

    # ── Market mode + scans + execution plan ─────────────────────────────────
    market_mode: Any = None
    sniper_setup: Any = None
    flow_setup: Any = None
    stop_hunt: Any = None
    rr_guide: Any = None
    scenario: Any = None

    # ── Entry / sizing (from `signal`) ───────────────────────────────────────
    entry_p: float = 0.0
    sl_p: float = 0.0
    tp1_p: float = 0.0
    tp2_p: float = 0.0
    tp3_p: float = 0.0
    lot: float = 0.0

    # ── SMC confluence overlay (P2.2; populated only when the flag is on) ─────
    smc: Any = None


def analyze(
    *,
    df_h4: pd.DataFrame,
    df_d: pd.DataFrame,
    df_w: pd.DataFrame,
    df_m: pd.DataFrame,
    settings: Optional[Settings] = None,
    current_price: Optional[float] = None,
    df_d_prob: Optional[pd.DataFrame] = None,
    df_m15: Optional[pd.DataFrame] = None,
    mtf_data: Any = None,
    td_mtf: Any = None,
    vrvp_bins: int = 24,
) -> Analysis:
    """Run the full rich market analysis and return an :class:`Analysis`.

    Mirrors the legacy ``app.py`` analysis block (v26 lines ~548-649) exactly.
    ``df_d_prob`` defaults to ``df_d`` (the probability symbol == trade symbol
    case). ``df_m15``, ``mtf_data`` and ``td_mtf`` are optional broker-coupled
    enrichments — left ``None`` they simply yield ``None`` fields and skip the
    intraday sniper/flow scan (which the dashboard only runs in SNIPER/FLOW
    mode with a live M15 feed anyway).
    """
    s = settings or DEFAULTS
    if df_d_prob is None:
        df_d_prob = df_d

    last = df_h4.iloc[-1]
    curr_price = (current_price if current_price is not None
                  else round(float(last["close"]), 2))

    # ── Pivots / winter levels ───────────────────────────────────────────────
    winter = get_winter_levels(df_d, df_w, df_m)
    d_piv = winter["D"]
    mr_ms = calc_mr_ms(d_piv)
    dev_piv, dev_delta_p = calc_developing_pivot(df_d)
    dev_mr_ms = calc_mr_ms(dev_piv) if dev_piv else mr_ms

    # ── Range / ATR / VWAP / CZ / stops / anti-chase / reach ─────────────────
    adr, adr_pctile = calc_adr(df_d, s.adr_base)
    atr_val, _ = calc_atr_wilder(df_h4, s.atr_period)
    atr_d1_val, _ = calc_atr_wilder(df_d, s.atr_period)
    vwap_price, vwap_delta, vwap_b1u, vwap_b1d, vwap_b2u, vwap_b2d = calc_vwap(df_h4)
    vwap_zone = get_vwap_zone(vwap_price, d_piv, mr_ms)
    cz_list = find_cz(winter, threshold=s.cz_threshold)
    long_stop, short_stop, atr_floor = calc_atr_stop(curr_price, atr_d1_val, s.k_floor)
    buf_r2, buf_s2, delta_r2, delta_s2 = calc_anti_chase(d_piv, s.anti_chase_pct)
    cl_pct, used_pct, live_pct = calc_reach(df_d, adr)

    # ── Probabilities (live/CV) + matrix (static) ────────────────────────────
    probs, prob_counts, prob_eligible, prob_total = calc_level_probs(
        df_d_prob, d_piv, mr_ms, s.lookback, s.adr_cv, s.adr_base)
    step_probs_rolling = calc_step_probs(df_d_prob, d_piv, s.lookback, s.adr_cv, s.adr_base)
    step_probs_touch = calc_step_from_touch_probs(probs)
    p_up, p_down, bias = calc_prob_hl(df_d_prob, s.lookback, adr)

    mx_probs, mx_counts, mx_eligible, mx_total = calc_matrix_probs(
        df_d_prob, d_piv, mr_ms, s.lookback)
    mx_steps = calc_matrix_steps(df_d_prob, d_piv, s.lookback)
    mx_step_touch = calc_step_from_touch_probs(mx_probs)
    mx_up, mx_down, mx_bias = calc_prob_hl(df_d_prob, s.lookback, None)

    # ── Trend / structure / signal / hint ────────────────────────────────────
    trend_dir, trend_pat = detect_trend(df_h4, n=s.swing_order)
    ms = detect_market_structure(df_h4, n=s.swing_order)
    signal, confidence, bull_sc, bear_sc, rsi_v, reasons = score_signal(
        df_h4, d_piv, mr_ms, trend_dir, p_up)
    hint, hint_detail = generate_hint(
        signal, trend_dir, p_up, p_down, confidence, live_pct, s.gate_thr)
    context_str = get_context(curr_price, d_piv, mr_ms, trend_dir)

    # ── ATLAS extras ─────────────────────────────────────────────────────────
    vr_val = calc_vr(df_d, adr)
    rw_val = calc_rw(df_d, s.lookback)
    sess_active, sess_overlap, sess_name = calc_session_status()
    yest_close = df_d.iloc[-2]["close"]
    u_step, d_step = calc_step_count(curr_price, d_piv, mr_ms, yest_close)
    near_name, near_dist = calc_nearest_pivot(curr_price, d_piv, mr_ms)
    live_probs = calc_live_probs(curr_price, d_piv, mr_ms, probs, adr)
    vwap_dir, vwap_dir_delta = calc_vwap_direction(df_h4, n=5)
    conf_label = map_confidence(confidence)
    time_status = calc_time_status()
    news_status, news_msg, news_event = check_news_filter()
    vol_regime, vol_scale = detect_volatility_regime(adr, adr_pctile)
    chase_on, adaptive_on = get_chase_adaptive(s.gate_thr, s.adr_cv)
    entry_ref = curr_price
    rw_status = calc_rw_status(vr_val)
    sess_tag = "Y" if sess_active else "N"

    # ── Fib / TD / MA / ICT / VRVP ───────────────────────────────────────────
    fib_levels, fib_swings = build_stable_fib_table(
        df_d, df_w, df_d_prob, d_piv, mr_ms,
        lookback=s.lookback, adr_cv=s.adr_cv, adr_base=s.adr_base,
        cz_thr=s.cz_threshold)
    td_h4 = calc_td_sequential(df_h4)
    ma_sys = calc_ma_system(df_h4, ema_periods=[9, 21, 50, 200],
                            sma_periods=[20, 50, 100, 200])
    ict_zones = ict_scan_all(df_h4, df_d, ms, d_piv, mr_ms, fib_levels,
                             curr_price, adr, vol_scale)
    vrvp = calc_vrvp(df_h4, bins=vrvp_bins)

    # ── SMC confluence overlay (P2.2) — informational on the Analysis; the LIVE
    # lower-only de-rate is applied in pipeline.phase3 behind the flag. Computed
    # only when enabled so the default path stays byte-for-byte unchanged. ──
    smc = None
    if getattr(s, "enable_smc_confluence", False):
        try:
            from xtrade.quant.signal_engine import (
                _cascade_state, _choch_liquidity_veto, _smc_confluence,
            )
            ms_d_smc = detect_market_structure(df_d, n=5)
            ms_h4_smc = detect_market_structure(df_h4, n=5)
            _choch_liquidity_veto(ms_d_smc, ict_zones, adr)
            _conf = _smc_confluence(curr_price, adr, ms_d_smc, ms_h4_smc, ict_zones)
            smc = {"confluence": _conf, "cascade": _cascade_state(_conf, ms_h4_smc)}
        except Exception:
            smc = None

    # ── Market mode + sniper/flow scans (intraday) ───────────────────────────
    market_mode = detect_market_mode(ms, vol_regime, sess_name, sess_active,
                                     adr_pctile, trend_dir, trend_pat,
                                     curr_price, d_piv)
    sniper_setup = (scan_sniper_setup(df_m15, ms, fib_levels, ict_zones,
                                      curr_price, atr_val)
                    if (df_m15 is not None and market_mode["mode"] in ("SNIPER", "FLOW"))
                    else None)
    flow_setup = (scan_flow_setup(df_m15, ms, fib_levels, curr_price, atr_val)
                  if (df_m15 is not None and market_mode["mode"] in ("FLOW", "SNIPER"))
                  else None)

    # ── Stop hunt / RR guide / scenario plan ─────────────────────────────────
    stop_hunt = calc_stop_hunt(df_h4, ms, curr_price, d_piv, mr_ms, atr_val)
    rr_guide = calc_exec_rr_guide(curr_price, d_piv, mr_ms, atr_floor)
    scenario = build_scenario_plan(curr_price, d_piv, mr_ms, trend_dir, ms,
                                   stop_hunt, rr_guide)

    # ── Entry / sizing (driven by `signal`, matching the dashboard) ──────────
    if signal == "BUY":
        entry_p = curr_price; sl_p = curr_price - atr_floor
        tp1_p = d_piv["R1"]; tp2_p = d_piv["R2"]; tp3_p = d_piv["R3"]
    elif signal == "SELL":
        entry_p = curr_price; sl_p = curr_price + atr_floor
        tp1_p = d_piv["S1"]; tp2_p = d_piv["S2"]; tp3_p = d_piv["S3"]
    else:
        entry_p = sl_p = tp1_p = tp2_p = tp3_p = 0
    # ── P3.6 structural SL override (H4-only, conf>=65, flag-gated) ───────────
    # Replace the wide ATR stop with a structural level (just beyond the protective
    # OB/FVG) when valid, so the risk-based lot below reflects the tighter, VALID
    # stop. STRICT guardrails: H4 timeframe ONLY and confidence >= 65 — otherwise
    # fall back to the ATR baseline (the conf=55 stress traded drawdown for return,
    # so marginal setups keep the wide stop). The 0.5xATR noise floor inside
    # calc_structural_stop caps the sizing risk; the SMC trap-veto guards the level.
    if (signal in ("BUY", "SELL") and getattr(s, "enable_structural_sl", False)
            and s.timeframe == "H4" and confidence >= 65):
        try:
            from xtrade.risk.stops import calc_structural_stop
            _ss = calc_structural_stop(entry_p, signal, ict_zones, ms, atr_floor)
            if _ss["valid"]:
                sl_p = _ss["sl"]
        except Exception:
            pass
    lot = (lot_size_calc(entry_p, sl_p, account_balance=s.account_balance,
                         risk_percent=s.risk_percent,
                         contract_size=symbols.contract_size(s.symbol),
                         usd_factor=symbols.usd_pnl_factor(s.symbol, entry_p),
                         min_lot=symbols.min_lot(s.symbol))
           if signal != "WAIT" else 0)

    return Analysis(
        df_h4=df_h4, df_d=df_d, df_w=df_w, df_m=df_m, df_d_prob=df_d_prob, df_m15=df_m15,
        curr_price=curr_price, winter=winter, d_piv=d_piv, mr_ms=mr_ms,
        dev_piv=dev_piv, dev_delta_p=dev_delta_p, dev_mr_ms=dev_mr_ms,
        adr=adr, adr_pctile=adr_pctile, atr_val=atr_val, atr_d1_val=atr_d1_val,
        vr_val=vr_val, rw_val=rw_val, rw_status=rw_status,
        vol_regime=vol_regime, vol_scale=vol_scale,
        vwap_price=vwap_price, vwap_delta=vwap_delta, vwap_b1u=vwap_b1u,
        vwap_b1d=vwap_b1d, vwap_b2u=vwap_b2u, vwap_b2d=vwap_b2d,
        vwap_zone=vwap_zone, vwap_dir=vwap_dir, vwap_dir_delta=vwap_dir_delta,
        cz_list=cz_list, long_stop=long_stop, short_stop=short_stop, atr_floor=atr_floor,
        buf_r2=buf_r2, buf_s2=buf_s2, delta_r2=delta_r2, delta_s2=delta_s2,
        cl_pct=cl_pct, used_pct=used_pct, live_pct=live_pct,
        probs=probs, prob_counts=prob_counts, prob_eligible=prob_eligible,
        prob_total=prob_total, step_probs_rolling=step_probs_rolling,
        step_probs_touch=step_probs_touch, p_up=p_up, p_down=p_down, bias=bias,
        live_probs=live_probs,
        mx_probs=mx_probs, mx_counts=mx_counts, mx_eligible=mx_eligible,
        mx_total=mx_total, mx_steps=mx_steps, mx_step_touch=mx_step_touch,
        mx_up=mx_up, mx_down=mx_down, mx_bias=mx_bias,
        trend_dir=trend_dir, trend_pat=trend_pat, ms=ms, mtf_data=mtf_data,
        signal=signal, confidence=confidence, bull_sc=bull_sc, bear_sc=bear_sc,
        rsi_v=rsi_v, reasons=reasons, hint=hint, hint_detail=hint_detail,
        conf_label=conf_label, context_str=context_str,
        sess_active=sess_active, sess_overlap=sess_overlap, sess_name=sess_name,
        sess_tag=sess_tag, yest_close=yest_close, u_step=u_step, d_step=d_step,
        near_name=near_name, near_dist=near_dist, time_status=time_status,
        news_status=news_status, news_msg=news_msg, news_event=news_event,
        chase_on=chase_on, adaptive_on=adaptive_on, entry_ref=entry_ref,
        fib_levels=fib_levels, fib_swings=fib_swings, td_h4=td_h4, td_mtf=td_mtf,
        ma_sys=ma_sys, ict_zones=ict_zones, vrvp=vrvp,
        market_mode=market_mode, sniper_setup=sniper_setup, flow_setup=flow_setup,
        stop_hunt=stop_hunt, rr_guide=rr_guide, scenario=scenario,
        entry_p=entry_p, sl_p=sl_p, tp1_p=tp1_p, tp2_p=tp2_p, tp3_p=tp3_p, lot=lot,
        smc=smc,
    )


def analyze_live(
    symbol: str,
    settings: Optional[Settings] = None,
    *,
    source: Any = None,
    prob_symbol: Optional[str] = None,
    bars: Optional[int] = None,
    vrvp_bins: int = 24,
    with_mtf: bool = True,
    with_intraday: bool = True,
) -> Optional[Analysis]:
    """Fetch a symbol's frames via a DataSource and run :func:`analyze`.

    The convenience entry the dashboard (and any CLI) calls: it pulls H4/D/W/M
    (plus the probability symbol's daily and intraday M15) through the injected
    :class:`~xtrade.engineering.datasource.DataSource`, computes the
    broker-coupled multi-timeframe enrichments, then hands everything to the
    pure :func:`analyze`. Returns ``None`` if any core timeframe is
    unavailable. Broker imports stay lazy so this module is import-clean.

    Mirrors the legacy ``app.py`` fetch block (v26 lines ~548-550, 576, 621,
    637) exactly, so the dashboard's numbers do not move.
    """
    from xtrade.engineering.datasource import get_default_source
    s = settings or DEFAULTS
    src = source or get_default_source()
    n_bars = bars if bars is not None else s.bars

    df_h4 = src.get_ohlcv(symbol, s.timeframe, n_bars)
    df_d = src.get_daily_ohlcv(symbol, 400)
    df_w = src.get_weekly_ohlcv(symbol, 60)
    df_m = src.get_monthly_ohlcv(symbol, 36)
    if any(x is None for x in (df_h4, df_d, df_w, df_m)):
        return None

    ps = prob_symbol or getattr(s, "prob_symbol", symbol)
    df_d_prob = df_d if ps == symbol else (src.get_daily_ohlcv(ps, 400) or df_d)
    df_m15 = src.get_ohlcv(symbol, "M15", 100) if with_intraday else None

    mtf_data = td_mtf = None
    if with_mtf:
        from xtrade.quant.smc import mtf_trend
        from xtrade.quant.signals import td_multi_tf
        mtf_data = mtf_trend(symbol)
        td_mtf = td_multi_tf(symbol)

    return analyze(
        df_h4=df_h4, df_d=df_d, df_w=df_w, df_m=df_m, settings=s,
        df_d_prob=df_d_prob, df_m15=df_m15, mtf_data=mtf_data, td_mtf=td_mtf,
        vrvp_bins=vrvp_bins,
    )
