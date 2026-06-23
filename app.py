"""
GOLD AI PRO v4.1 — Winter + Harmonic v2 + Volume v2
═══════════════════════════════════════════════════════
[v4.1 UPGRADE]
  HARMONIC v2:
    ✦ รองรับ M15/M30 ขึ้นไป (adaptive swing order ตาม TF)
    ✦ Quality Score 0-100% วัดจากระยะห่างของ ratio กับค่า ideal
    ✦ เพิ่ม Pattern: ABCD, Three Drives, Deep Crab, Alt Bat
    ✦ Multi-TF Scan พร้อมกัน → หา Confluence ข้าม TF
    ✦ Volume Confirmation ที่จุด D
    ✦ Trend Alignment Score
    ✦ Dedup ป้องกัน pattern ซ้ำซ้อน
    ✦ Minimum XA range filter ตาม TF

  VOLUME v2:
    ✦ Volume-Price Divergence (Bullish/Bearish)
    ✦ Delta Momentum (acceleration/deceleration)
    ✦ Volume Exhaustion / Climax Detection
    ✦ Consecutive Streak Analysis (ซื้อ/ขายติดต่อกี่ bar)
    ✦ VWAP Distance Band (±1σ ±2σ)
    ✦ Improved Weighted Scoring ที่ dynamic ตาม market condition
    ✦ Confirmation Level (1-5 stars)
"""

import MetaTrader5 as mt5
import pandas as pd
import numpy as np
import streamlit as st
from datetime import datetime, timedelta
import time
import json
import os
import plotly.graph_objects as go

# Stage 1 — Engineering core extracted to xtrade.engineering.*
from xtrade.engineering.mt5_client import (
    ensure_mt5,
    TF_MAP,
    get_ohlcv as _xt_get_ohlcv,
    get_daily_ohlcv as _xt_get_daily_ohlcv,
    get_weekly_ohlcv as _xt_get_weekly_ohlcv,
    get_monthly_ohlcv as _xt_get_monthly_ohlcv,
    get_tf_data as _xt_get_tf_data,
)
from xtrade.engineering.persistence import load_log
from xtrade.engineering import persistence as _persistence
from xtrade.engineering import execution as _execution

# Stage 2 — Quant core extracted to xtrade.quant.*
from xtrade.quant.indicators import (
    calc_pivot, calc_developing_pivot, get_winter_levels,
    calc_adr, calc_atr_wilder, calc_reach,
    calc_stochastic, calc_ma_system, calc_vwap,
    calc_mr_ms, get_vwap_zone,
    calc_vr, calc_rw, calc_vwap_direction, calc_rw_status,
)
from xtrade.quant.probability import (
    find_cz, calc_prob_hl, calc_level_probs, calc_prob_accuracy,
    calc_step_probs, calc_step_from_touch_probs,
    calc_matrix_probs, calc_matrix_steps,
    calc_step_count, calc_nearest_pivot, calc_live_probs,
)
from xtrade.quant.smc import (
    FIB_RETRACE, FIB_EXTENSIONS, GOLDEN_ZONE, DEEP_ZONE,
    find_structure_swings, find_impulse_move,
    calc_fib_zones, calc_fib_touch_prob, build_stable_fib_table,
    detect_trend, detect_market_structure, mtf_trend,
)
from xtrade.quant.ict import (
    ict_detect_fvg, ict_detect_ob, ict_detect_demand_supply,
    ict_find_confluence, ict_detect_liquidity_levels, ict_scan_all,
)
from xtrade.quant.volume import (
    calc_vrvp, calc_volume_all,
    analyze_volume_v2 as _xt_analyze_volume_v2,
)
from xtrade.quant.signals import (
    gen_quick_edge, gen_one_line_summary,
    generate_hint, score_signal, get_context, calc_anti_chase,
    calc_td_sequential, td_multi_tf, map_confidence,
    get_chase_adaptive,
    detect_market_mode, scan_sniper_setup, scan_flow_setup,
    build_scenario_plan,
)
from xtrade.quant.decision import ai_decision_engine
from xtrade import symbols

# Stage 3 — Risk core extracted to xtrade.risk.*
from xtrade.risk.sizing import lot_size_calc as _xt_lot_size_calc
from xtrade.risk.stops import calc_atr_stop, calc_stop_hunt, calc_exec_rr_guide
from xtrade.risk.metrics import calc_full_trade_stats, calc_per_strategy_stats
from xtrade.risk.monte_carlo import bootstrap_simulation
from xtrade.risk.news_filter import check_news_filter
from xtrade.risk.regime import detect_volatility_regime
from xtrade.risk.kill_switch import (
    check_kill_switch,
    clear_persistent_override,
    clear_runtime_override,
    force_flat_all,
    is_persistent_override_active,
)
from xtrade.workflow.paper_trading import SimulatedBroker as _SimulatedBroker
from xtrade.portfolio import compliance as _compliance
from xtrade.workflow.pipeline import (
    phase1_data_preparation as _phase1,
    phase2_alpha_research as _phase2,
    phase3_risk_assessment as _phase3,
    run_pipeline as _run_pipeline,
)

# Stage 4 — Portfolio core extracted to xtrade.portfolio.*
from xtrade.portfolio.session import calc_session_status, calc_time_status

# Stage 5 — UI helpers extracted to xtrade.ui.*
from xtrade.ui.palette import C
from xtrade.ui.colors import colored, G, R, Cy, Y, Go, Ice, Gy
from xtrade.ui.markdown import md
from xtrade.ui.legend import get_defs_string

# Section 3 — UI decoupling + dashboard auth + secure I/O
from xtrade.ui.auth import require_auth
from xtrade.ui.page import apply_page_config_and_css
from xtrade.ui.sidebar import render_sidebar, sync_to_defaults
from xtrade.engineering.secure_io import harden_default_state_files

# Phase 3 — unified analysis engine (single source of truth) + extracted panels
from xtrade.quant.analysis import analyze_live
from xtrade.ui.panels.header import render_header
from xtrade.ui.panels.context import PanelContext
from xtrade.ui.panels.overview import render as render_overview
from xtrade.ui.panels.probability import render as render_probability
from xtrade.ui.panels.structure import render as render_structure
from xtrade.ui.panels.zones import render as render_zones
from xtrade.ui.panels.execution import render as render_execution
from xtrade.ui.panels.reporting import render as render_reporting

# ═══════════════════════════════════════════════════════
# GLOBAL CONFIG
# ═══════════════════════════════════════════════════════
SYMBOL      = "GOLDm#"
PROB_SYMBOL = "XAUUSD"

TIMEFRAME       = mt5.TIMEFRAME_H4
BARS            = 2000
ADR_BASE        = 5
ATR_PERIOD      = 14
LOOKBACK        = 250
ADR_CV          = 1.0
K_FLOOR         = 1.00
ACCOUNT_BALANCE = 10000
RISK_PERCENT    = 1.0
TRADE_LOG_FILE  = "winter_trade_log.json"
GATE_THR        = 50
ANTI_CHASE_PCT  = 0.2
CZ_THRESHOLD    = 6.0
SWING_ORDER     = 20

VOLUME_SPIKE_MULT = 1.5
OBV_TREND_PERIOD  = 20
MFI_OVERBOUGHT    = 80
MFI_OVERSOLD      = 20

if not ensure_mt5():
    st.error("❌ MT5 Connection Failed"); st.stop()

def analyze_volume_v2(df):
    return _xt_analyze_volume_v2(df, mfi_overbought=MFI_OVERBOUGHT, mfi_oversold=MFI_OVERSOLD)

def lot_size_calc(entry, sl):
    return _xt_lot_size_calc(entry, sl, account_balance=ACCOUNT_BALANCE, risk_percent=RISK_PERCENT,
                             contract_size=symbols.contract_size(SYMBOL),
                             usd_factor=symbols.usd_pnl_factor(SYMBOL, entry),
                             min_lot=symbols.min_lot(SYMBOL))

# ═══════════════════════════════════════════════════════
# DATA FUNCTIONS (unchanged from v4)
# ═══════════════════════════════════════════════════════
@st.cache_data(ttl=30)
def get_ohlcv(symbol, tf, bars):
    return _xt_get_ohlcv(symbol, tf, bars)

@st.cache_data(ttl=30)
def get_daily_ohlcv(symbol, days=400):
    return _xt_get_daily_ohlcv(symbol, days)

@st.cache_data(ttl=3600)
def get_weekly_ohlcv(symbol, weeks=60):
    return _xt_get_weekly_ohlcv(symbol, weeks)

@st.cache_data(ttl=3600)
def get_monthly_ohlcv(symbol, months=36):
    return _xt_get_monthly_ohlcv(symbol, months)



# ═══════════════════════════════════════════════════════
# ★ STOCHASTIC OSCILLATOR (%K / %D)
# ═══════════════════════════════════════════════════════


# ═══════════════════════════════════════════════════════
# ★ EMA / SMA SYSTEM + MOVING AVERAGE ANALYSIS
# ═══════════════════════════════════════════════════════



# ═══════════════════════════════════════════════════════
# ★ PROBABILITY MATRIX — Static mode (no cv filter)
# ═══════════════════════════════════════════════════════



# ═══════════════════════════════════════════════════════
# ★ FIBONACCI SYSTEM v3 — Multi-Structure · Liquidity Zone · Confluence
# ═══════════════════════════════════════════════════════
# Design Principles:
#   1. ใช้ 3 โครงสร้าง: Major (200 bars) + Intermediate (80 bars) + Minor (30 bars)
#   2. Fibonacci = Liquidity Zone ไม่ใช่เส้น → Golden Zone 0.5-0.705
#   3. ลาก Fib เฉพาะ Impulse Move ที่มี BOS ยืนยัน
#   4. Confluence: Fib + Pivot + ICT (OB, FVG) → ★ Rating
#   5. Multi-TF: H4 + D1 + W1 → ต้อง align ≥2 TF



# ═══════════════════════════════════════════════════════
# ★ ICT ZONES — FVG / IFVG / Order Block / Demand-Supply
# ═══════════════════════════════════════════════════════



# ═══════════════════════════════════════════════════════
# ★ VRVP — Volume Range Visible Profile
# ═══════════════════════════════════════════════════════



# ═══════════════════════════════════════════════════════
# ★ TD SEQUENTIAL (Tom DeMark) — Setup 9 + Countdown 13
# ═══════════════════════════════════════════════════════



# ═══════════════════════════════════════════════════════
# ★ 14 ATLAS-ALIGNED FUNCTIONS (v4.2)
# ═══════════════════════════════════════════════════════

# [1] VR — Volatility Ratio = today_range / ADR

# [2] RW — Range Width (cumulative daily range sum)

# [3] SESS — Session Filter (is market actively trading?)

# [4] Step — count levels crossed today (U=up steps, D=down steps)

# [5] Near — find nearest pivot level + distance

# [6] UpNow / DnNow — LIVE probability adjusted for intraday position

# [7] VWAP Direction — slope of VWAP over last N bars

# [8] Conf mapping — confidence % → Low/Med/High

# [9] Time status — OPEN/CLOSED/PRE (market session check)

# ═══════════════════════════════════════════════════════
# ★ NEWS FILTER — ป้องกันเข้าเทรดช่วงข่าวแรง
# ═══════════════════════════════════════════════════════


# [10] Chase/Adaptive flags from settings

# [11] Entry reference — last known price for ATR Stop calc
# (This is simply curr_price — displayed explicitly)

# [12] Defs — mode description string

# ═══════════════════════════════════════════════════════
# ★ MARKET MODE DETECTOR + SNIPER / FLOW SYSTEM
# ═══════════════════════════════════════════════════════



# ═══════════════════════════════════════════════════════
# ★ STOP HUNT MODULE + EXEC RR GUIDE + SCENARIO PLAN
# ═══════════════════════════════════════════════════════



# [14] RW status — classify range width

def save_trade_log(record):
    return _persistence.save_trade_log(record, trade_log_file=TRADE_LOG_FILE)

MODE = "LIVE"  # set by the sidebar; default before sidebar runs


def execute_trade(signal, entry, sl, tp, lot_size, *, strategy="dashboard_inline", regime=None):
    """Wrapper used by the dashboard's inline FIRE button. Tags fills as
    'dashboard_inline' by default so per-strategy stats can separate them
    from pipeline-driven and daemon-driven trades.
    """
    if MODE == "PAPER":
        return _SimulatedBroker()(signal, entry, sl, tp, lot_size,
                                    symbol=SYMBOL, strategy=strategy)
    return _execution.execute_trade(signal, entry, sl, tp, lot_size,
                                    symbol=SYMBOL, trade_log_file=TRADE_LOG_FILE,
                                    strategy=strategy, regime=regime)

def get_positions():
    return _execution.get_positions(symbol=SYMBOL)

def close_pos(ticket):
    return _execution.close_pos(ticket, symbol=SYMBOL, trade_log_file=TRADE_LOG_FILE)

def get_mt5_deal_history(symbol, days=30):
    return _execution.get_mt5_deal_history(symbol, days)



# ══════════════ VOLUME MONITOR v2 ══════════════════════
# ═══════════════════════════════════════════════════════
def get_tf_data(symbol, tf_name='M1', bars=100):
    return _xt_get_tf_data(symbol, tf_name, bars)



# ═══════════════════════════════════════════════════════


# ═══════════════════════════════════════════════════════
# STREAMLIT PAGE SETUP — Section 3: extracted to xtrade.ui.page
# Auth gate runs immediately after page config; everything below is gated.
# ═══════════════════════════════════════════════════════
apply_page_config_and_css()
require_auth()

# Retroactively harden any state files left over from previous runs.
# (New writes already use secure_write_json with chmod 0o600.)
harden_default_state_files()

# ═══════════════════════════════════════════════════════
# SIDEBAR — Section 3: extracted to xtrade.ui.sidebar.render_sidebar
# ═══════════════════════════════════════════════════════
_sb = render_sidebar(default_symbol=SYMBOL)

# Re-publish into the legacy globals the rest of app.py reads.
SYMBOL                   = _sb.symbol
PROB_SYMBOL              = _sb.prob_symbol
MODE                     = _sb.mode
LOOKBACK                 = _sb.lookback
K_FLOOR                  = _sb.k_floor
ACCOUNT_BALANCE          = _sb.account_balance
RISK_PERCENT             = _sb.risk_percent
GATE_THR                 = _sb.gate_thr
ADR_CV                   = _sb.adr_cv
CZ_THRESHOLD             = _sb.cz_threshold
SWING_ORDER              = _sb.swing_order
VRVP_BINS                = _sb.vrvp_bins
auto_refresh             = _sb.auto_refresh
MAX_DAILY_LOSS           = _sb.max_daily_loss
MAX_CONSEC_LOSSES        = _sb.max_consec_losses
MAX_CONCURRENT_POSITIONS = _sb.max_concurrent_positions
MANUAL_KILL_SWITCH       = _sb.manual_kill_switch
COMPLIANCE_PRESET        = _sb.compliance_preset

# Sync to the central Settings so every downstream gate reads the live values.
sync_to_defaults(_sb)
from xtrade.config import DEFAULTS as _XT_DEFAULTS


@st.cache_data(ttl=30)
def cached_analysis(symbol, prob_symbol, timeframe, bars, lookback, adr_base,
                    atr_period, k_floor, anti_chase_pct, adr_cv, gate_thr,
                    swing_order, cz_threshold, vrvp_bins):
    """Unified fetch + analysis, cached against Streamlit's rerun storm.

    Streamlit reruns the whole script on every widget interaction. Previously
    that refetched H4 (which was UNcached) and recomputed the entire ~70-value
    analysis each time. Now one cached call serves the whole page, keyed on
    every sidebar param so a setting change busts it. ``_XT_DEFAULTS`` is
    already synced from the sidebar, so the cache-key params and the engine
    inputs agree.
    """
    return analyze_live(symbol, _XT_DEFAULTS, prob_symbol=prob_symbol,
                        bars=bars, vrvp_bins=vrvp_bins)


# ═══════════════════════════════════════════════════════
# STAGE 7 — KILL SWITCH STATUS BANNER + MODE BADGE
# ═══════════════════════════════════════════════════════
# Kill switch is evaluated against the LOG that matches the current MODE.
# PAPER mode reads paper_trade_log.json so the dashboard banner reflects
# paper PnL — same data execute_trade will use to block paper fills.
_ks_log_for_banner = (
    _XT_DEFAULTS.paper_trade_log_file if MODE == "PAPER" else TRADE_LOG_FILE
)
_ks_allow, _ks_reason = check_kill_switch(
    trade_log_file=_ks_log_for_banner,
    max_daily_loss=MAX_DAILY_LOSS,
    max_consec_losses=MAX_CONSEC_LOSSES,
    manual_override=MANUAL_KILL_SWITCH,
    account_balance=ACCOUNT_BALANCE,
    risk_percent=RISK_PERCENT,
)
_mode_color = C["orange"] if MODE == "PAPER" else C["green"]
_mode_label = "📄 PAPER" if MODE == "PAPER" else "🔴 LIVE"
md(
    f"<div style='display:inline-block;background:rgba(0,0,0,0.4);"
    f"border:1px solid {_mode_color};border-radius:4px;padding:3px 10px;"
    f"margin-bottom:6px;font-size:0.78em;font-weight:700;color:{_mode_color};'>"
    f"MODE: {_mode_label}</div>"
)
if not _ks_allow:
    _persistent_tripped, _persistent_state = is_persistent_override_active()
    _extra_line = ""
    if _persistent_tripped and _persistent_state:
        _ts = _persistent_state.get("ts_tripped", "?")
        _closed_n = len(_persistent_state.get("positions_closed", []))
        _ff_mode = _persistent_state.get("mode", "?")
        _extra_line = (
            f"<br><span style='color:{C['orange']};font-size:0.75em;'>"
            f"Force-flat at {_ts} UTC ({_ff_mode}): {_closed_n} positions closed. "
            f"Use 'Clear Override' in the sidebar to resume.</span>"
        )
    md(
        f"<div style='background:rgba(255,68,68,0.18);border:2px solid {C['red']};"
        f"border-radius:6px;padding:12px 16px;margin-bottom:8px;'>"
        f"<span style='color:{C['red']};font-weight:700;font-size:1.05em;'>"
        f"🚫 KILL SWITCH TRIPPED</span> "
        f"<span style='color:{C['white']};font-size:0.9em;'>— {_ks_reason}</span><br>"
        f"<span style='color:{C['gray']};font-size:0.75em;'>"
        f"All new orders will be rejected by execute_trade until the condition clears."
        f"</span>{_extra_line}</div>"
    )
else:
    md(
        f"<div style='background:rgba(0,255,136,0.06);border-left:3px solid {C['green']};"
        f"border-radius:4px;padding:6px 12px;margin-bottom:8px;font-size:0.78em;'>"
        f"<span style='color:{C['green']};font-weight:700;'>✓ Kill switch armed</span> "
        f"<span style='color:{C['gray']};'>— daily-loss ≤ -${MAX_DAILY_LOSS:.0f}, "
        f"consec-losses ≤ {MAX_CONSEC_LOSSES}, max positions ≤ {MAX_CONCURRENT_POSITIONS}"
        f"</span></div>"
    )

# ═══════════════════════════════════════════════════════
# STAGE 7+ — OPEN PAPER POSITIONS (manual close)
# ═══════════════════════════════════════════════════════
_paper_broker_for_panel = _SimulatedBroker()
_open_paper = _paper_broker_for_panel.list_open()
if _open_paper or MODE == "PAPER":
    with st.expander(
        f"📄 Paper Positions ({len(_open_paper)} open)",
        expanded=(MODE == "PAPER" and len(_open_paper) > 0),
    ):
        if not _open_paper:
            st.write("No open paper positions.")
        else:
            for _pp in _open_paper:
                _c1, _c2, _c3, _c4, _c5 = st.columns([1, 1, 1, 2, 1])
                _c1.write(f"**#{_pp['ticket']}**")
                _c2.write(f"{_pp['signal']} {_pp['lot']} lot")
                _c3.write(f"@ {_pp['entry']}")
                _c4.write(f"SL {_pp.get('sl', '—')} / TP {_pp.get('tp', '—')}")
                if _c5.button(f"Close #{_pp['ticket']}", key=f"close_paper_{_pp['ticket']}"):
                    # Use last H4 close as the simulated exit
                    _df_for_close = _xt_get_ohlcv(SYMBOL, TIMEFRAME, 5)
                    _exit_price = (round(float(_df_for_close["close"].iloc[-1]), 2)
                                    if _df_for_close is not None and len(_df_for_close) > 0
                                    else _pp["entry"])
                    _closed, _msg = _paper_broker_for_panel.close(_pp["ticket"], close_price=_exit_price)
                    if _closed:
                        st.success(_msg)
                    else:
                        st.error(_msg)
                    st.rerun()

# ═══════════════════════════════════════════════════════
# PIPELINE VERDICT — dry-run of phases 1-3 + Fire via Pipeline button
# ═══════════════════════════════════════════════════════
# Runs xtrade.workflow.pipeline.phase1_data_preparation through
# phase3_risk_assessment as a preview. Independent compute from the inline
# dashboard rendering below — if the two diverge, the dashboard has stale
# state or someone changed a Quant function without regenerating fixtures.
try:
    _pipe_data = _phase1(SYMBOL, _XT_DEFAULTS)
    _pipe_signals = _phase2(_pipe_data, _XT_DEFAULTS)
    _pipe_verdict = _phase3(_pipe_signals, _pipe_data, _XT_DEFAULTS)
    _pipe_error = None
except RuntimeError as _exc:
    _pipe_data = _pipe_signals = _pipe_verdict = None
    _pipe_error = str(_exc)

with st.expander("🤖 PIPELINE VERDICT (xtrade.workflow.pipeline preview)",
                  expanded=False):
    if _pipe_error:
        st.error(f"Pipeline phase 1 failed: {_pipe_error}")
    elif _pipe_verdict is None:
        st.warning("Pipeline did not produce a verdict.")
    else:
        _ps = _pipe_signals
        _pv = _pipe_verdict
        _dir_color = (C["green"] if _ps.direction == "BUY"
                       else C["red"] if _ps.direction == "SELL"
                       else C["yellow"])
        md(
            f"<div style='display:flex;gap:24px;align-items:center;font-size:0.9em;'>"
            f"<div><span style='color:{C['gray']};'>direction:</span> "
            f"<span style='color:{_dir_color};font-weight:700;'>{_ps.direction}</span></div>"
            f"<div><span style='color:{C['gray']};'>confidence:</span> {_ps.confidence}</div>"
            f"<div><span style='color:{C['gray']};'>trend:</span> {_ps.trend}</div>"
            f"<div><span style='color:{C['gray']};'>entry/sl/tp:</span> "
            f"{_ps.entry} / {_ps.sl} / {_ps.tp}</div>"
            f"</div>"
        )
        _allow_color = C["green"] if _pv.allow else C["red"]
        md(
            f"<div style='display:flex;gap:24px;align-items:center;font-size:0.9em;margin-top:6px;'>"
            f"<div><span style='color:{C['gray']};'>verdict.allow:</span> "
            f"<span style='color:{_allow_color};font-weight:700;'>{_pv.allow}</span></div>"
            f"<div><span style='color:{C['gray']};'>reason:</span> {_pv.reason}</div>"
            f"<div><span style='color:{C['gray']};'>sized_lot:</span> {_pv.sized_lot}</div>"
            f"<div><span style='color:{C['gray']};'>news:</span> {_pv.news_status}</div>"
            f"<div><span style='color:{C['gray']};'>vol:</span> {_pv.vol_regime}</div>"
            f"</div>"
        )

        st.divider()

        _c1, _c2 = st.columns([3, 2])
        with _c1:
            if _pv.allow:
                _label = f"🤖 Fire via Pipeline  ({MODE} · {_ps.direction} · {_pv.sized_lot} lot)"
                _disabled = False
                _help = ("Runs the full 6-phase pipeline: phase1 (data) -> phase2 (signal) "
                         "-> phase3 (risk gates) -> phase4 (broker) -> phase5 (allocator) -> "
                         "phase6 (monitor). Uses the live MT5 broker in LIVE mode, "
                         "SimulatedBroker in PAPER mode.")
            else:
                _label = f"🤖 Fire via Pipeline  (BLOCKED: {_pv.reason})"
                _disabled = True
                _help = ("Pipeline phase3 blocked this trade. See verdict.reason above. "
                         "Common reasons: SIGNAL_WAIT, NEWS_DANGER, LOT_BELOW_MIN.")
            if st.button(_label, disabled=_disabled, use_container_width=True, help=_help):
                _broker = _SimulatedBroker() if MODE == "PAPER" else None
                _result = _run_pipeline(symbol=SYMBOL, settings=_XT_DEFAULTS,
                                          broker=_broker, mode=MODE,
                                          strategy="pipeline")
                if _result.fill is None:
                    st.error(f"No fill: {_result.skip_reason or 'unknown'}")
                else:
                    _f = _result.fill
                    if _f.ticket is not None:
                        st.success(f"{_f.mode} #{_f.ticket}: {_f.message}")
                    elif _f.mode == "SKIPPED":
                        st.warning(_f.message)
                    else:
                        st.error(_f.message)
                st.rerun()
        with _c2:
            st.caption(
                f"Pipeline source of truth · MODE={MODE} · "
                f"symbol={SYMBOL} · price={_pipe_data.current_price}"
            )

# ═══════════════════════════════════════════════════════
# WINTER EDITION UI
# ═══════════════════════════════════════════════════════
if True:
    md(f"""<div style='background:linear-gradient(135deg,#0a1628,#0d2040,#152050);border:1px solid {C["ice"]};border-radius:8px;
         padding:12px 20px;margin-bottom:8px;'>
      <div style='display:flex;justify-content:space-between;align-items:center;'>
        <div><span style='color:{C["ice"]};font-size:1.3em;font-weight:700;'>❄️ GOLD AI PRO v4.2 · Winter</span>
          <span class='fix-tag'>ATLAS-14</span></div>
        <div style='text-align:right;'><span style='color:{C["gray"]};font-size:0.75em;'>{SYMBOL} · H4 | {datetime.now().strftime('%Y.%m.%d %H:%M')}</span></div>
      </div>
      <div style='font-size:0.72em;color:{C["cyan"]};margin-top:4px;line-height:1.6;'>
        ADR_ATR · Nova(HL={SWING_ORDER}) · Lk={LOOKBACK} [2ADR] · CZ thr={CZ_THRESHOLD}
      </div>
    </div>""")

    # ── Unified analysis (Phase 3) ───────────────────────────────────────────
    # ONE cached call replaces the old inline ~70-value compute block AND the
    # uncached H4 refetch. The engine is xtrade.quant.analysis.analyze — the
    # SAME one the pipeline uses, so dashboard and automation can't diverge.
    A = cached_analysis(SYMBOL, PROB_SYMBOL, "H4", BARS, LOOKBACK, ADR_BASE,
                        ATR_PERIOD, K_FLOOR, ANTI_CHASE_PCT, ADR_CV, GATE_THR,
                        SWING_ORDER, CZ_THRESHOLD, VRVP_BINS)
    if A is None:
        st.error("❌ Cannot fetch data"); st.stop()
    # Derived display value shared by panels — computed once, passed via ctx.
    hint_color = C['green'] if A.hint == 'BUY' else C['red'] if A.hint == 'SELL' else C['yellow']

    # Account reporting (NOT market analysis — stays in the dashboard layer):
    # trade stats from the log + MT5 deal history, plus the UI legend string.
    _mt5_deals = get_mt5_deal_history(SYMBOL, days=30)
    trade_stats = calc_full_trade_stats(TRADE_LOG_FILE, _mt5_deals)
    hit_wins = trade_stats['wins']
    hit_total = trade_stats['total']
    hit_rate = trade_stats['win_rate']
    risk_m = {
        'sharpe': trade_stats['sharpe'],
        'profit_factor': trade_stats['profit_factor'],
        'max_dd': trade_stats['max_drawdown'],
        'expectancy': trade_stats['expectancy'],
        'source': f"Trade Log ({trade_stats['total']} trades)" if trade_stats['total'] > 0 else 'N/A',
    }
    defs_str = get_defs_string(ADR_CV, LOOKBACK)
    # Hoisted M15 volume analysis — computed once, shared by the zones panel
    # (display) and the execution panel (exec-summary score) via ctx.
    _cached_vol_analysis = None
    try:
        _vol_df = get_tf_data(SYMBOL, 'M15', 100)
        if _vol_df is not None and len(_vol_df) >= 20:
            _vol_df = calc_volume_all(_vol_df, mfi_period=14,
                                      obv_period=OBV_TREND_PERIOD,
                                      spike_mult=VOLUME_SPIKE_MULT)
            _cached_vol_analysis = analyze_volume_v2(_vol_df)
    except Exception:
        _cached_vol_analysis = None

    render_header(A)
    # Phase 3: explicit panel context replaces the globals() bridge.
    ctx = PanelContext(SYMBOL=SYMBOL, PROB_SYMBOL=PROB_SYMBOL, MODE=MODE, TIMEFRAME=TIMEFRAME, BARS=BARS, LOOKBACK=LOOKBACK, ADR_BASE=ADR_BASE, ATR_PERIOD=ATR_PERIOD, ADR_CV=ADR_CV, K_FLOOR=K_FLOOR, ANTI_CHASE_PCT=ANTI_CHASE_PCT, GATE_THR=GATE_THR, SWING_ORDER=SWING_ORDER, CZ_THRESHOLD=CZ_THRESHOLD, VRVP_BINS=VRVP_BINS, ACCOUNT_BALANCE=ACCOUNT_BALANCE, RISK_PERCENT=RISK_PERCENT, TRADE_LOG_FILE=TRADE_LOG_FILE, MAX_DAILY_LOSS=MAX_DAILY_LOSS, MAX_CONSEC_LOSSES=MAX_CONSEC_LOSSES, MAX_CONCURRENT_POSITIONS=MAX_CONCURRENT_POSITIONS, MANUAL_KILL_SWITCH=MANUAL_KILL_SWITCH, COMPLIANCE_PRESET=COMPLIANCE_PRESET, auto_refresh=auto_refresh, OBV_TREND_PERIOD=OBV_TREND_PERIOD, VOLUME_SPIKE_MULT=VOLUME_SPIKE_MULT, MFI_OVERBOUGHT=MFI_OVERBOUGHT, MFI_OVERSOLD=MFI_OVERSOLD, trade_stats=trade_stats, hit_wins=hit_wins, hit_total=hit_total, hit_rate=hit_rate, risk_m=risk_m, defs_str=defs_str, hint_color=hint_color, mt5_deals=_mt5_deals, positions=get_positions(), cached_vol_analysis=_cached_vol_analysis, execute_trade=execute_trade, get_positions=get_positions, close_pos=close_pos, lot_size_calc=lot_size_calc, analyze_volume_v2=analyze_volume_v2, get_ohlcv=get_ohlcv, get_tf_data=get_tf_data, save_trade_log=save_trade_log, get_mt5_deal_history=get_mt5_deal_history, get_daily_ohlcv=get_daily_ohlcv, get_weekly_ohlcv=get_weekly_ohlcv, get_monthly_ohlcv=get_monthly_ohlcv)
    render_overview(A, ctx)
    render_probability(A, ctx)
    render_structure(A, ctx)
    render_zones(A, ctx)
    render_execution(A, ctx)
    render_reporting(A, ctx)
