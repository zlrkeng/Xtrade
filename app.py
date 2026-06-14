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
    return _xt_lot_size_calc(entry, sl, account_balance=ACCOUNT_BALANCE, risk_percent=RISK_PERCENT)

# ═══════════════════════════════════════════════════════
# DATA FUNCTIONS (unchanged from v4)
# ═══════════════════════════════════════════════════════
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


def execute_trade(signal, entry, sl, tp, lot_size, *, strategy="dashboard_inline"):
    """Wrapper used by the dashboard's inline FIRE button. Tags fills as
    'dashboard_inline' by default so per-strategy stats can separate them
    from pipeline-driven and daemon-driven trades.
    """
    if MODE == "PAPER":
        return _SimulatedBroker()(signal, entry, sl, tp, lot_size,
                                    symbol=SYMBOL, strategy=strategy)
    return _execution.execute_trade(signal, entry, sl, tp, lot_size,
                                    symbol=SYMBOL, trade_log_file=TRADE_LOG_FILE,
                                    strategy=strategy)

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

    df_h4=get_ohlcv(SYMBOL,TIMEFRAME,BARS); df_d=get_daily_ohlcv(SYMBOL,400)
    df_w=get_weekly_ohlcv(SYMBOL,60); df_m=get_monthly_ohlcv(SYMBOL,36)
    df_d_prob=df_d if PROB_SYMBOL==SYMBOL else (get_daily_ohlcv(PROB_SYMBOL,400) or df_d)
    if any(x is None for x in [df_h4,df_d,df_w,df_m]): st.error("❌ Cannot fetch data"); st.stop()

    last=df_h4.iloc[-1]; curr_price=round(last['close'],2)
    winter=get_winter_levels(df_d,df_w,df_m); d_piv=winter['D']; mr_ms=calc_mr_ms(d_piv)
    # ★ Developing Pivot (realtime — today's H/L/C)
    dev_piv, dev_delta_p = calc_developing_pivot(df_d)
    dev_mr_ms = calc_mr_ms(dev_piv) if dev_piv else mr_ms
    adr,adr_pctile=calc_adr(df_d,ADR_BASE); atr_val,_=calc_atr_wilder(df_h4,ATR_PERIOD); atr_d1_val,_=calc_atr_wilder(df_d,ATR_PERIOD)
    vwap_price,vwap_delta,vwap_b1u,vwap_b1d,vwap_b2u,vwap_b2d=calc_vwap(df_h4); vwap_zone=get_vwap_zone(vwap_price,d_piv,mr_ms)
    cz_list=find_cz(winter,threshold=CZ_THRESHOLD)
    long_stop,short_stop,atr_floor=calc_atr_stop(curr_price,atr_d1_val,K_FLOOR)
    buf_r2,buf_s2,delta_r2,delta_s2=calc_anti_chase(d_piv,ANTI_CHASE_PCT)
    cl_pct,used_pct,live_pct=calc_reach(df_d,adr)
    probs,prob_counts,prob_eligible,prob_total=calc_level_probs(df_d_prob,d_piv,mr_ms,LOOKBACK,ADR_CV,ADR_BASE)
    step_probs_rolling=calc_step_probs(df_d_prob,d_piv,LOOKBACK,ADR_CV,ADR_BASE)
    step_probs_touch=calc_step_from_touch_probs(probs)
    p_up,p_down,bias=calc_prob_hl(df_d_prob,LOOKBACK,adr)

    # ★ PROBABILITY MATRIX — static mode (no cv filter)
    mx_probs, mx_counts, mx_eligible, mx_total = calc_matrix_probs(df_d_prob, d_piv, mr_ms, LOOKBACK)
    mx_steps = calc_matrix_steps(df_d_prob, d_piv, LOOKBACK)
    mx_step_touch = calc_step_from_touch_probs(mx_probs)
    mx_up, mx_down, mx_bias = calc_prob_hl(df_d_prob, LOOKBACK, None)  # no adr filter
    trend_dir,trend_pat=detect_trend(df_h4,n=SWING_ORDER)
    ms = detect_market_structure(df_h4, n=SWING_ORDER)  # Full market structure
    mtf_data=mtf_trend(SYMBOL)
    signal,confidence,bull_sc,bear_sc,rsi_v,reasons=score_signal(df_h4,d_piv,mr_ms,trend_dir,p_up)
    hint,hint_detail=generate_hint(signal,trend_dir,p_up,p_down,confidence,live_pct,GATE_THR)
    context_str=get_context(curr_price,d_piv,mr_ms,trend_dir)

    # ★ 14 ATLAS-aligned calculations
    vr_val = calc_vr(df_d, adr)                                         # [1] VR
    rw_val = calc_rw(df_d, LOOKBACK)                                     # [2] RW
    sess_active, sess_overlap, sess_name = calc_session_status()          # [3] SESS
    yest_close = df_d.iloc[-2]['close']
    u_step, d_step = calc_step_count(curr_price, d_piv, mr_ms, yest_close)  # [4] Step
    near_name, near_dist = calc_nearest_pivot(curr_price, d_piv, mr_ms)   # [5] Near
    live_probs = calc_live_probs(curr_price, d_piv, mr_ms, probs, adr)   # [6] UpNow/DnNow
    vwap_dir, vwap_dir_delta = calc_vwap_direction(df_h4, n=5)            # [7] VWAP Dir
    conf_label = map_confidence(confidence)                               # [8] Conf label
    time_status = calc_time_status()                                      # [9] Time status
    news_status, news_msg, news_event = check_news_filter()               # [NEW] News filter
    vol_regime, vol_scale = detect_volatility_regime(adr, adr_pctile)     # [NEW] Volatility regime
    chase_on, adaptive_on = get_chase_adaptive(GATE_THR, ADR_CV)          # [10] Chase/Adaptive
    entry_ref = curr_price                                                # [11] Entry ref
    defs_str = get_defs_string(ADR_CV, LOOKBACK)                          # [12] Defs
    # ★ Trade Stats (single call — replaces calc_hit_rate + calc_risk_metrics)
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
    rw_status = calc_rw_status(vr_val)                                    # [14] RW status
    sess_tag = 'Y' if sess_active else 'N'

    # ★ FIBONACCI D1+W1 Stable System
    fib_levels, fib_swings = build_stable_fib_table(
        df_d, df_w, df_d_prob, d_piv, mr_ms,
        lookback=LOOKBACK, adr_cv=ADR_CV, adr_base=ADR_BASE, cz_thr=CZ_THRESHOLD
    )

    # ★ TD Sequential (H4 + MTF)
    td_h4 = calc_td_sequential(df_h4)
    td_mtf = td_multi_tf(SYMBOL)

    # ★ Moving Average System (H4)
    ma_sys = calc_ma_system(df_h4, ema_periods=[9, 21, 50, 200], sma_periods=[20, 50, 100, 200])

    # ★ ICT Zones (FVG + IFVG + OB + Demand/Supply on H4 + D1)
    ict_zones = ict_scan_all(df_h4, df_d, ms, d_piv, mr_ms, fib_levels, curr_price, adr, vol_scale)

    # ★ VRVP (Volume Range Visible Profile on H4)
    if 'VRVP_BINS' not in dir(): VRVP_BINS = 24
    vrvp = calc_vrvp(df_h4, bins=VRVP_BINS)

    # ★ MARKET MODE + SNIPER/FLOW SCANNER
    market_mode = detect_market_mode(ms, vol_regime, sess_name, sess_active, adr_pctile,
                                      trend_dir, trend_pat, curr_price, d_piv)
    # Scan setups based on mode
    df_m15 = get_ohlcv(SYMBOL, mt5.TIMEFRAME_M15, 100)
    sniper_setup = scan_sniper_setup(df_m15, ms, fib_levels, ict_zones, curr_price, atr_val) if market_mode['mode'] in ['SNIPER','FLOW'] else None
    flow_setup = scan_flow_setup(df_m15, ms, fib_levels, curr_price, atr_val) if market_mode['mode'] in ['FLOW','SNIPER'] else None

    # ★ STOP HUNT + RR GUIDE + SCENARIO
    stop_hunt = calc_stop_hunt(df_h4, ms, curr_price, d_piv, mr_ms, atr_val)
    rr_guide = calc_exec_rr_guide(curr_price, d_piv, mr_ms, atr_floor)
    scenario = build_scenario_plan(curr_price, d_piv, mr_ms, trend_dir, ms, stop_hunt, rr_guide)

    if signal=='BUY': entry_p=curr_price;sl_p=curr_price-atr_floor;tp1_p=d_piv['R1'];tp2_p=d_piv['R2'];tp3_p=d_piv['R3']
    elif signal=='SELL': entry_p=curr_price;sl_p=curr_price+atr_floor;tp1_p=d_piv['S1'];tp2_p=d_piv['S2'];tp3_p=d_piv['S3']
    else: entry_p=sl_p=tp1_p=tp2_p=tp3_p=0
    lot=lot_size_calc(entry_p,sl_p) if signal!='WAIT' else 0

    c1,c2,c3,c4,c5=st.columns([2,2,1.5,1.5,1.5])
    c1.metric("💰 GOLD",f"${curr_price:,.2f}",delta=f"{curr_price-df_h4.iloc[-2]['close']:+.2f}")
    hint_color=C['green'] if hint=='BUY' else C['red'] if hint=='SELL' else C['yellow']
    c2.markdown(f"<div style='text-align:center;padding:6px;'><div style='color:{C['gray']};font-size:0.7em;'>HINT</div><div style='color:{hint_color};font-size:2em;font-weight:700;'>{hint}</div><div style='color:{C['gray']};font-size:0.65em;'>{hint_detail}</div></div>",unsafe_allow_html=True)
    c3.metric("📊 ATR D1",f"${atr_d1_val:.2f}"); c4.metric("📈 ADR(5)",f"${adr:.2f}",delta=f"P{adr_pctile:.0f}%")
    c5.metric("🎯 Conf",f"{confidence}%",delta=f"B:{bull_sc}/S:{bear_sc}")
    st.divider()

    # ═══════════════════════════════════════════════════════
    # ★★★ PRIORITY ZONE — เห็นทันทีไม่ต้องเลื่อน ★★★
    # ═══════════════════════════════════════════════════════

    # ── PROB SUMMARY BAR ──
    p = probs
    up_avg = round((p['pMR1']+p['pR1']+p['pMR2']+p['pR2'])/4, 1)
    dn_avg = round((p['pMS1']+p['pS1']+p['pMS2']+p['pS2'])/4, 1)
    prob_winner = 'UP' if up_avg > dn_avg else 'DN' if dn_avg > up_avg else 'EVEN'
    pw_col = C['green'] if prob_winner == 'UP' else C['red'] if prob_winner == 'DN' else C['yellow']
    pw_emoji = '🟢' if prob_winner == 'UP' else '🔴' if prob_winner == 'DN' else '⚪'

    # Top zone
    all_z = [('MR1',p['pMR1'],'UP'),('R1',p['pR1'],'UP'),('MS1',p['pMS1'],'DN'),('S1',p['pS1'],'DN')]
    top_zone = max(all_z, key=lambda x: x[1])

    # Scenario summary
    sc_plan = scenario
    bb = sc_plan['battle_bias']
    bb_col = C['green'] if bb == 'BUY' else C['red'] if bb == 'SELL' else C['yellow']

    md(f"""<div style='border:2px solid {pw_col};border-radius:10px;padding:14px 18px;margin-bottom:10px;background:rgba(0,0,0,0.3);'>
      <div style='font-size:0.72em;color:{C["gray"]};letter-spacing:2px;margin-bottom:6px;'>★ PROBABILITY FOCUS</div>
      <div style='font-size:0.88em;'>
        {pw_emoji} {Ice('ฝั่งที่ได้เปรียบ:')} {colored(prob_winner, pw_col)}
        &nbsp;|&nbsp; {G('UP ' + format(up_avg,'.1f') + '%')} vs {R('DN ' + format(dn_avg,'.1f') + '%')}
        &nbsp;|&nbsp; {Ice('โซนใกล้สุด:')} {colored(top_zone[0] + ' ' + str(top_zone[1]) + '%', C['green'] if top_zone[2]=='UP' else C['red'])}
        &nbsp;|&nbsp; {Y('pPivot ' + str(p.get('pPivot',0)) + '%')}
      </div>
      <div style='font-size:0.82em;margin-top:8px;'>
        {colored('⚔️ BATTLE:', bb_col)}
        {G('↑ BUY')} &gt; {mr_ms['MR1']:.2f}
        &nbsp;|&nbsp; {R('↓ SELL')} &lt; {d_piv['P']:.2f}
        &nbsp;|&nbsp; {Y('⏸ WAIT')} {sc_plan['c']['range']}
      </div>
    </div>""")

    col_l,col_r=st.columns([1.1,1])
    with col_l:
        md(f"<div class='section-title'>❄️ WINTER PIVOT LEVELS (D/W/M)</div>")
        d=winter['D'];wl=winter['W'];ml=winter['M']
        md(f"""<div class='winter-block'>{Ice('Standard:')} D P={Go(format(d['P'],".1f"))} S1={R(format(d['S1'],".1f"))} R1={G(format(d['R1'],".1f"))}<br>
          &nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;W P={Go(format(wl['P'],".1f"))} S1={R(format(wl['S1'],".1f"))} R1={G(format(wl['R1'],".1f"))}<br>
          &nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;M P={Go(format(ml['P'],".1f"))} S1={R(format(ml['S1'],".1f"))} R1={G(format(ml['R1'],".1f"))}</div>""")
        # Developing Pivot (realtime)
    with col_r:
        md(f"<div class='section-title'>🧠 HINT ANALYSIS</div>")
        hcss='hint-buy' if hint=='BUY' else 'hint-sell' if hint=='SELL' else 'hint-wait'
        tcol=C['green'] if trend_dir=='UP' else C['red'] if trend_dir=='DOWN' else C['yellow']
        rs=Y('[EARLY]') if live_pct<50 else colored('[MID]',C['orange']) if live_pct<80 else R('[LATE]')
        tfr=" | ".join([f"{k}={G(v) if v=='UP' else R(v) if v in ['DOWN','DN'] else Y(v)}" for k,v in mtf_data.items()])
        # [3] SESS color
        sess_col = C['green'] if sess_active else C['red']
        # [7] VWAP Dir color
        vdir_col = C['green'] if vwap_dir=='Up' else C['red'] if vwap_dir=='Down' else C['gray']
        # [8] Conf color
        conf_col = C['green'] if conf_label=='High' else C['yellow'] if conf_label=='Med' else C['red']
        # [9] Time color
        time_col = C['green'] if time_status=='OPEN' else C['red'] if time_status=='CLOSED' else C['yellow']
        md(f"""<div class='{hcss}' style='font-size:0.76em;line-height:1.75;'>
          {Ice('HINT:')} {colored(hint,hint_color)} SESS={colored(sess_tag,sess_col)} · {colored(hint_detail,C['gray'])}<br>
          {Ice('Time:')} {colored(time_status,time_col)} &nbsp;|&nbsp;
          {Ice('Step:')} U {Go(str(u_step))} / D {Go(str(d_step))} &nbsp;|&nbsp;
          {Ice('Trend(H4):')} {colored(trend_dir,tcol)} ({trend_pat})<br>
          {Ice('Structure:')} {colored(str(ms['bos_count']),C['green'] if ms['bos_dir']=='BULL' else C['red'])} BOS {colored(ms['bos_dir'],tcol)} &nbsp;|&nbsp;
          Phase: {colored(ms['phase'],C['green'] if ms['phase']=='IMPULSE' else C['yellow'] if ms['phase']=='CORRECTION' else C['gray'])} &nbsp;|&nbsp;
          Str: {colored(str(ms['strength'])+'/100',C['green'] if ms['strength']>=60 else C['yellow'] if ms['strength']>=35 else C['red'])}
          {colored(' ⚠️CHoCH@'+format(ms['choch_price'],'.2f'),C['orange']) if ms['choch'] else ''}<br>
          {Ice('Lk=')}{SWING_ORDER} {Ice('Near=')}{Go(near_name)} &nbsp;|&nbsp;
          {Ice('Vol:')} VR={Go(format(vr_val,'.2f'))} &nbsp;|&nbsp;
          {Ice('Conf:')} {colored(conf_label,conf_col)}<br>
          {Ice('Reach:')} cl {cl_pct:.1f}% | used {used_pct:.1f}% | live {live_pct:.1f}% {rs}<br>
          {Ice('VWAP=')}{vwap_price:.2f} Δ={vwap_delta:+.2f} &nbsp;|&nbsp;
          Dir:{colored(vwap_dir,vdir_col)} &nbsp;|&nbsp;
          Zone: {Y(vwap_zone)}<br>
          {Ice('VWAP Bands:')} {Gy(f'-2σ={vwap_b2d:.2f}')} {Cy(f'-1σ={vwap_b1d:.2f}')} {Go(f'VWAP={vwap_price:.2f}')} {Cy(f'+1σ={vwap_b1u:.2f}')} {Gy(f'+2σ={vwap_b2u:.2f}')}<br>
          {Ice('Gate thr ')}{GATE_THR}% * Chase:{Go('ON' if chase_on else 'OFF')} * Adaptive:{Go('ON' if adaptive_on else 'OFF')} &nbsp;|&nbsp;
          RW:{Y(rw_status)}<br>
          {Ice('News:')} {colored(news_msg, C['red'] if news_status=='DANGER' else C['yellow'] if news_status=='CAUTION' else C['green'])}<br>
          {Ice('Vol Regime:')} {colored(vol_regime+' (×'+format(vol_scale,'.1f')+')', C['red'] if vol_regime=='EXTREME' else C['yellow'] if vol_regime=='HIGH' else C['green'] if vol_regime=='NORMAL' else C['gray'])}<br>
          {colored(context_str,C['ice'])}<br>
          {Ice('TF:')} {tfr}
        </div>""")
    st.divider()

    md(f"<div class='section-title'>🔧 ATR / ADR</div>")
    ca,cb=st.columns(2)
    with ca:
        md(f"""<div class='winter-block' style='font-size:0.76em;line-height:1.75;'>
          {Ice('Ref ADR(B=5)=')}{adr:.2f} (P{adr_pctile:.0f}%) | {Ice('ATR(14,D1 Wilder)=')}{Go(f'{atr_d1_val:.2f}')} | {Ice('ATR H4=')}{Gy(f'{atr_val:.2f}')}<br>
          {Ice('K-Floor ATR×K (K=')}{K_FLOOR:.2f}{Ice(')')} = {Go(f'{atr_floor:.2f}')}<br>
          {Ice('ATR Stop')} (Entry=Last {Go(format(entry_ref,'.2f'))}):<br>
          &nbsp;&nbsp; {G('Long')} {G(f'{long_stop:.2f}')} &nbsp;|&nbsp; {R('Short')} {R(f'{short_stop:.2f}')}<br>
          {Ice('Anti-chase:')} R2 ±{buf_r2:.2f} (~0.200%) | S2 ±{buf_s2:.2f} (~0.200%)<br>
          {Ice('Δ to R2:')} {G(f'{delta_r2:.2f}')} &nbsp;&nbsp; {Ice('Δ to S2:')} {R(f'{delta_s2:.2f}')}
        </div>""")
    with cb:
        md(f"""<div class='winter-block' style='font-size:0.76em;line-height:1.75;'>
          {Ice('P=')}{Go(format(d_piv['P'],".2f"))} | {G('R1=')}{d_piv['R1']:.2f} {G('R2=')}{d_piv['R2']:.2f} {G('R3=')}{d_piv['R3']:.2f}<br>
          {R('S1=')}{d_piv['S1']:.2f} {R('S2=')}{d_piv['S2']:.2f} {R('S3=')}{d_piv['S3']:.2f}<br>
          {Ice('MR1=')}{mr_ms['MR1']:.2f} {Ice('MR2=')}{mr_ms['MR2']:.2f} {Ice('MR3=')}{mr_ms['MR3']:.2f}<br>
          {Y('MS1=')}{mr_ms['MS1']:.2f} {Y('MS2=')}{mr_ms['MS2']:.2f} {Y('MS3=')}{mr_ms['MS3']:.2f}
        </div>""")
    st.divider()

    # ★ NEW ROW: LIVE PROBABILITY (UpNow/DnNow) + System Status
    md(f"<div class='section-title'>⚡ LIVE — สถานะปัจจุบัน (Real-time)</div>")
    lp_l, lp_r = st.columns(2)
    with lp_l:
        lp = live_probs
        md(f"""<div class='winter-block' style='font-size:0.76em;line-height:1.8;'>
          {Ice('── UpNow (Live) ──')}<br>
          {G('▲')} R1 → {G(format(lp['R1'],'.1f')+'%')} &nbsp; MR1 → {G(format(lp['MR1'],'.1f')+'%')}<br>
          {G('▲')} R2 → {G(format(lp['R2'],'.1f')+'%')} &nbsp; MR2 → {G(format(lp['MR2'],'.1f')+'%')}<br>
          {G('▲')} R3 → {G(format(lp['R3'],'.1f')+'%')} &nbsp; MR3 → {G(format(lp['MR3'],'.1f')+'%')}<br>
          {Ice('── DnNow (Live) ──')}<br>
          {R('▼')} S1 → {R(format(lp['S1'],'.1f')+'%')} &nbsp; MS1 → {R(format(lp['MS1'],'.1f')+'%')}<br>
          {R('▼')} S2 → {R(format(lp['S2'],'.1f')+'%')} &nbsp; MS2 → {R(format(lp['MS2'],'.1f')+'%')}<br>
          {R('▼')} S3 → {R(format(lp['S3'],'.1f')+'%')} &nbsp; MS3 → {R(format(lp['MS3'],'.1f')+'%')}
        </div>""")
    with lp_r:
        # Sharpe color
        sh_col = C['green'] if risk_m['sharpe'] > 1 else C['yellow'] if risk_m['sharpe'] > 0 else C['red']
        # Profit Factor color
        pf_col = C['green'] if risk_m['profit_factor'] > 1.5 else C['yellow'] if risk_m['profit_factor'] > 1 else C['red']
        md(f"""<div class='winter-block' style='font-size:0.76em;line-height:1.8;'>
          {Ice('── System Status ──')}<br>
          {Ice('VR=')} {Go(format(vr_val,'.2f'))} &nbsp;|&nbsp; {Ice('RW=')} {Y(format(rw_val,'.1f'))} ({Y(rw_status)})<br>
          {Ice('Session:')} {colored(sess_name, C['green'] if sess_active else C['red'])} ({sess_tag}) &nbsp;|&nbsp;
          {'🔥 ' + colored('OVERLAP',C['gold']) if sess_overlap else ''}<br>
          {Ice('Defs:')} {Y(defs_str)}<br>
          {Ice('Hit=')} {Go(format(hit_rate,'.1f')+'%')} ({hit_wins}/{hit_total})<br>
          {Ice('── Risk Metrics ──')}<br>
          {Ice('Sharpe=')} {colored(format(risk_m['sharpe'],'.2f'),sh_col)} &nbsp;|&nbsp;
          {Ice('PF=')} {colored(format(risk_m['profit_factor'],'.2f'),pf_col)} &nbsp;|&nbsp;
          {Ice('MaxDD=')} {R(format(risk_m['max_dd'],'.2f'))}<br>
          {Ice('Exp=')} {Go(format(risk_m['expectancy'],'.2f'))} &nbsp;|&nbsp;
          {Gy(risk_m['source'])}<br><br>
          {Ice('── Momentum (Real-time) ──')}<br>
          {Ice('RSI:')} {colored(f'{rsi_v:.1f}',C['red'] if rsi_v>65 else C['green'] if rsi_v<35 else C['white'])}
          | Bull:{bull_sc} Bear:{bear_sc}<br>
          {Ice('Prob(H/L):')} {G(f'{p_up:.1f}')}% / {R(f'{p_down:.1f}')}% Q={Y(bias)}
        </div>""")
    st.divider()

    md(f"<div class='section-title'>📊 ATLAS — สถิติการถึงเป้า (ย้อนหลัง {LOOKBACK} วัน)</div>")

    def _sb(pct, col):
        filled = max(1, min(10, int(pct / 10)))
        return f"<span style='color:{col};font-family:monospace;'>{'█'*filled}{'░'*(10-filled)}</span>"

    cp1,cp2=st.columns(2)
    p = probs; pc = prob_counts
    with cp1:
        md(f"""<div class='winter-block' style='font-size:0.76em;line-height:1.75;'>
          {Go('Pivot =')} {Go(format(d_piv['P'],'.2f'))} &nbsp;|&nbsp;
          {Gy(f'Lk={LOOKBACK} n={prob_eligible}/{prob_total} cv={ADR_CV:.1f}')}<br>
          {Ice('════ UPSIDE — TOUCH PROB ════')}<br>
          &nbsp; {Go(format(mr_ms['MR1'],'.2f'))} (MR1) {G(str(p['pMR1'])+"%")} [{pc['pMR1']}/{prob_eligible}ครั้ง] {_sb(p['pMR1'], C['green'])} {'⭐' if p['pMR1']>=50 else ''}<br>
          &nbsp; {Go(format(d_piv['R1'],'.2f'))} (R1) &nbsp;{G(str(p['pR1'])+"%")} [{pc['pR1']}/{prob_eligible}ครั้ง] {_sb(p['pR1'], C['green'])}<br>
          &nbsp; {Go(format(mr_ms['MR2'],'.2f'))} (MR2) {G(str(p['pMR2'])+"%")} [{pc['pMR2']}/{prob_eligible}ครั้ง] {_sb(p['pMR2'], C['yellow'])}<br>
          &nbsp; {Go(format(d_piv['R2'],'.2f'))} (R2) &nbsp;{G(str(p['pR2'])+"%")} [{pc['pR2']}/{prob_eligible}ครั้ง] {_sb(p['pR2'], C['yellow'])}<br>
          &nbsp; {Go(format(mr_ms['MR3'],'.2f'))} (MR3) {G(str(p['pMR3'])+"%")} [{pc['pMR3']}/{prob_eligible}ครั้ง] {_sb(p['pMR3'], C['orange'])}<br>
          &nbsp; {Go(format(d_piv['R3'],'.2f'))} (R3) &nbsp;{G(str(p['pR3'])+"%")} [{pc['pR3']}/{prob_eligible}ครั้ง] {_sb(p['pR3'], C['red'])}<br>
          {Ice('════ DOWNSIDE — TOUCH PROB ════')}<br>
          &nbsp; {Go(format(mr_ms['MS1'],'.2f'))} (MS1) {R(str(p['pMS1'])+"%")} [{pc['pMS1']}/{prob_eligible}ครั้ง] {_sb(p['pMS1'], C['green'])} {'⭐' if p['pMS1']>=50 else ''}<br>
          &nbsp; {Go(format(d_piv['S1'],'.2f'))} (S1) &nbsp;{R(str(p['pS1'])+"%")} [{pc['pS1']}/{prob_eligible}ครั้ง] {_sb(p['pS1'], C['green'])}<br>
          &nbsp; {Go(format(mr_ms['MS2'],'.2f'))} (MS2) {R(str(p['pMS2'])+"%")} [{pc['pMS2']}/{prob_eligible}ครั้ง] {_sb(p['pMS2'], C['yellow'])}<br>
          &nbsp; {Go(format(d_piv['S2'],'.2f'))} (S2) &nbsp;{R(str(p['pS2'])+"%")} [{pc['pS2']}/{prob_eligible}ครั้ง] {_sb(p['pS2'], C['yellow'])}<br>
          &nbsp; {Go(format(mr_ms['MS3'],'.2f'))} (MS3) {R(str(p['pMS3'])+"%")} [{pc['pMS3']}/{prob_eligible}ครั้ง] {_sb(p['pMS3'], C['orange'])}<br>
          &nbsp; {Go(format(d_piv['S3'],'.2f'))} (S3) &nbsp;{R(str(p['pS3'])+"%")} [{pc['pS3']}/{prob_eligible}ครั้ง] {_sb(p['pS3'], C['red'])}<br>
          {Y('● pPivot=')} {Y(str(p.get('pPivot',0))+"%")} [{pc.get("pPivot",0)}/{prob_eligible}ครั้ง]
        </div>""")
    with cp2:
        spt=step_probs_touch; sr=step_probs_rolling
        md(f"""<div class='winter-block' style='font-size:0.78em;line-height:1.8;'>
          {Ice('── Step Extension (Touch-Ratio) ──')}<br>
          {G('▲ R1→R2')} {spt['up_r1r2']:.1f}% [n={sr['base_r1r2']}] | {G('R2→R3')} {spt['up_r2r3']:.1f}%<br>
          {G('▲ MR1→MR2')} {spt['up_mr1mr2']:.1f}% | {G('MR2→MR3')} {spt['up_mr2mr3']:.1f}%<br>
          {R('▼ S1→S2')} {spt['dn_s1s2']:.1f}% [n={sr['base_s1s2']}] | {R('S2→S3')} {spt['dn_s2s3']:.1f}%<br>
          {R('▼ MS1→MS2')} {spt['dn_ms1ms2']:.1f}% | {R('MS2→MS3')} {spt['dn_ms2ms3']:.1f}%
        </div>""")

        # ── TOP ZONES (แตะบ่อยสุด) ──
        all_zones = [
            ('MR1', p['pMR1'], pc['pMR1'], 'UP'),
            ('R1',  p['pR1'],  pc['pR1'],  'UP'),
            ('MR2', p['pMR2'], pc['pMR2'], 'UP'),
            ('R2',  p['pR2'],  pc['pR2'],  'UP'),
            ('MR3', p['pMR3'], pc['pMR3'], 'UP'),
            ('R3',  p['pR3'],  pc['pR3'],  'UP'),
            ('MS1', p['pMS1'], pc['pMS1'], 'DN'),
            ('S1',  p['pS1'],  pc['pS1'],  'DN'),
            ('MS2', p['pMS2'], pc['pMS2'], 'DN'),
            ('S2',  p['pS2'],  pc['pS2'],  'DN'),
            ('MS3', p['pMS3'], pc['pMS3'], 'DN'),
            ('S3',  p['pS3'],  pc['pS3'],  'DN'),
        ]
        top5 = sorted(all_zones, key=lambda x: -x[1])[:5]
        md(f"<div style='font-size:0.76em;padding:6px 0;'>{Ice('── โซนที่แตะบ่อยสุด (Top 5) ──')}</div>")
        for rank, (name, pct, cnt_v, side) in enumerate(top5, 1):
            zc = C['green'] if side == 'UP' else C['red']
            medal = '🥇' if rank == 1 else '🥈' if rank == 2 else '🥉' if rank == 3 else f' {rank}.'
            md(f"<div style='font-size:0.74em;'>{medal} {colored(name, zc)} {pct}% ({cnt_v}/{prob_eligible} ครั้ง)</div>")

    # ── PROB ACCURACY ANALYSIS ──
    prob_acc = calc_prob_accuracy(probs, prob_counts, prob_eligible)

    # ═══════════════════════════════════════════════════════
    # ★ PROBABILITY MATRIX — Static (เทียบ Matrix system)
    # ═══════════════════════════════════════════════════════
    md(f"<div class='section-title'>🎲 MATRIX — สถิติการถึงเป้า (Static · ไม่ใช้ cv filter)</div>")
    mx_l, mx_r = st.columns(2)
    m = mx_probs
    ms_t = mx_step_touch
    qe_lines, magnet1, magnet2 = gen_quick_edge(curr_price, d_piv, mr_ms, m, mx_steps)
    one_line = gen_one_line_summary(curr_price, d_piv, p_up, p_down,
                                    mx_steps.get('up_r1r2', 0), mx_steps.get('dn_s1s2', 0))

    with mx_l:
        def _str_bar(pct, col):
            """สร้าง strength bar จาก probability %"""
            filled = max(1, min(10, int(pct / 10)))
            return f"<span style='color:{col};font-family:monospace;'>{'█'*filled}{'░'*(10-filled)}</span>"

        md(f"""<div class='winter-block' style='font-size:0.76em;line-height:1.75;'>
          {Go('Pivot =')} {Go(format(d_piv['P'],'.2f'))} &nbsp;|&nbsp; {Gy(f'Lk={LOOKBACK} n={mx_eligible} (static)')}<br>
          {Ice('════ UPSIDE — TOUCH PROB ════')}<br>
          &nbsp; {Go(format(mr_ms['MR1'],'.2f'))} (MR1) → {G(str(m['pMR1'])+"%")} {_str_bar(m['pMR1'], C['green'])} {'⭐' if m['pMR1']>=50 else ''}<br>
          &nbsp; {Go(format(d_piv['R1'],'.2f'))} (R1) &nbsp;→ {G(str(m['pR1'])+"%")} {_str_bar(m['pR1'], C['green'])}<br>
          &nbsp; {Go(format(mr_ms['MR2'],'.2f'))} (MR2) → {G(str(m['pMR2'])+"%")} {_str_bar(m['pMR2'], C['yellow'])}<br>
          &nbsp; {Go(format(d_piv['R2'],'.2f'))} (R2) &nbsp;→ {G(str(m['pR2'])+"%")} {_str_bar(m['pR2'], C['yellow'])}<br>
          &nbsp; {Go(format(mr_ms['MR3'],'.2f'))} (MR3) → {G(str(m['pMR3'])+"%")} {_str_bar(m['pMR3'], C['orange'])}<br>
          &nbsp; {Go(format(d_piv['R3'],'.2f'))} (R3) &nbsp;→ {G(str(m['pR3'])+"%")} {_str_bar(m['pR3'], C['red'])}<br>
          {Ice('Step Extension')}<br>
          &nbsp; R1 → R2 ≈ {G(format(ms_t['up_r1r2'],'.1f')+'%')}<br>
          &nbsp; R2 → R3 ≈ {G(format(ms_t['up_r2r3'],'.1f')+'%')}<br>
          {Ice('════ DOWNSIDE — TOUCH PROB ════')}<br>
          &nbsp; {Go(format(mr_ms['MS1'],'.2f'))} (MS1) → {R(str(m['pMS1'])+"%")} {_str_bar(m['pMS1'], C['green'])} {'⭐' if m['pMS1']>=50 else ''}<br>
          &nbsp; {Go(format(d_piv['S1'],'.2f'))} (S1) &nbsp;→ {R(str(m['pS1'])+"%")} {_str_bar(m['pS1'], C['green'])}<br>
          &nbsp; {Go(format(mr_ms['MS2'],'.2f'))} (MS2) → {R(str(m['pMS2'])+"%")} {_str_bar(m['pMS2'], C['yellow'])}<br>
          &nbsp; {Go(format(d_piv['S2'],'.2f'))} (S2) &nbsp;→ {R(str(m['pS2'])+"%")} {_str_bar(m['pS2'], C['yellow'])}<br>
          &nbsp; {Go(format(mr_ms['MS3'],'.2f'))} (MS3) → {R(str(m['pMS3'])+"%")} {_str_bar(m['pMS3'], C['orange'])}<br>
          &nbsp; {Go(format(d_piv['S3'],'.2f'))} (S3) &nbsp;→ {R(str(m['pS3'])+"%")} {_str_bar(m['pS3'], C['red'])}<br>
          {Ice('Step Extension')}<br>
          &nbsp; S1 → S2 ≈ {R(format(ms_t['dn_s1s2'],'.1f')+'%')}<br>
          &nbsp; S2 → S3 ≈ {R(format(ms_t['dn_s2s3'],'.1f')+'%')}
        </div>""")

    with mx_r:
        bal_col = C['green'] if p_up > p_down + 5 else C['red'] if p_down > p_up + 5 else C['yellow']
        bal_txt = 'แตะฝั่งบนได้เปรียบชัดเจนกว่า' if p_up > p_down + 5 else 'แตะฝั่งล่างได้เปรียบชัดเจนกว่า' if p_down > p_up + 5 else 'ทั้งสองฝั่งใกล้เคียง'
        md(f"""<div class='winter-block' style='font-size:0.76em;line-height:1.75;'>
          {Ice('════ BALANCE READ ════')}<br>
          • Up Hit Rate = {G(format(p_up,'.1f')+'%')}<br>
          • Down Hit Rate = {R(format(p_down,'.1f')+'%')}<br>
          &nbsp; {colored(bal_txt, bal_col)}<br><br>
          {Ice('════ QUICK EDGE ════')}<br>""")
        for qe in qe_lines:
            md(f"&nbsp; {qe}<br>")
        md(f"""<br>{Ice('════ ONE-LINE SUMMARY ════')}<br>
          {colored(one_line, C['gold'])}<br><br>
          {Ice('════ ATLAS vs MATRIX ════')}<br>
          {Gy('ATLAS (cv='+format(ADR_CV,'.1f')+'):')} {G(format(p_up,'.1f'))}% / {R(format(p_down,'.1f'))}% n={prob_eligible}<br>
          {Gy('Matrix (static):')} {G(format(mx_up,'.1f'))}% / {R(format(mx_down,'.1f'))}% n={mx_eligible}
        </div>""")
    st.divider()

    # ★ FIBONACCI v3 — Multi-Structure · Liquidity Zone
    md(f"<div class='section-title'>📐 FIBONACCI v3 · Multi-Structure</div>")
    d1s = fib_swings.get('d1', {})
    w1s = fib_swings.get('w1', {})
    structs = fib_swings.get('structures', {})
    trend_aligned = fib_swings.get('trend_align', False)

    d1_ok = d1s.get('high') is not None
    w1_ok = w1s.get('high') is not None

    if d1_ok or w1_ok:
        # Structure overview
        struct_parts = []
        for sname, sdata in structs.items():
            if sdata.get('high') is None: continue
            sc = C['green'] if sdata['dir'] == 'UP' else C['red']
            valid_tag = ' ✓' if sdata.get('valid') else ''
            struct_parts.append(
                f"{Ice(sname.upper()+'('+str(sdata['bars'])+')')}: "
                f"{colored(sdata['dir']+valid_tag, sc)}"
            )
        align_col = C['green'] if trend_aligned else C['yellow']
        align_txt = '✅ ALIGNED' if trend_aligned else '⚠️ MIXED'

        md(f"""<div style='font-size:0.74em;margin-bottom:8px;padding:6px 10px;background:rgba(255,255,255,0.02);border-radius:6px;'>
          {' &nbsp;|&nbsp; '.join(struct_parts)}<br>
          {Ice('Trend Align:')} {colored(align_txt, align_col)}
          {'  &nbsp;|&nbsp; ' + Ice('W1:') + ' ' + colored(w1s['dir'], C['green'] if w1s['dir']=='UP' else C['red']) if w1_ok else ''}
        </div>""")

        # ── Reliable Zones (★★★+ = multi-structure confluence) ──
        golden = [lv for lv in fib_levels if lv['stars'] >= 3 or lv.get('zone_name') == 'GOLDEN']
        reliable = [lv for lv in fib_levels if lv['stars'] >= 2 and lv not in golden]
        other = [lv for lv in fib_levels if lv['stars'] < 2 and lv not in golden]

        # Golden Zone highlight
        if golden:
            md(f"""<div style='color:{C['gold']};font-weight:700;font-size:0.85em;margin-bottom:4px;'>
               🏆 GOLDEN ZONES — High Confluence ({len(golden)} levels)</div>""")
            for lv in golden:
                stars_txt = '★' * min(lv['stars'], 5)
                src_tags = ''
                src_colors = {'MAJOR': C['cyan'], 'INTER': C['purple'], 'MINOR': C['green'], 'W1': C['gold']}
                for s in lv.get('sources', []):
                    sc = src_colors.get(s, C['gray'])
                    src_tags += f"<span style='display:inline-block;border:1px solid {sc};border-radius:3px;padding:0 4px;font-size:0.8em;color:{sc};margin-right:2px;'>{s}</span>"
                p_col = C['green'] if lv['prob'] >= 55 else C['yellow'] if lv['prob'] >= 30 else C['red']
                zone_name = lv.get('zone_name', '')
                zn_col = C['gold'] if zone_name == 'GOLDEN' else C['orange'] if zone_name == 'DEEP' else C['gray']
                near = abs(curr_price - lv['price']) < adr * 0.12
                near_tag = colored(' ◄ NEAR', C['gold']) if near else ''
                piv_tag = ' × ' + colored(lv['piv_match'], C['gold']) if lv.get('piv_match') else ''
                imp_tag = ' ⚡' if lv.get('impulse_valid') else ''

                md(f"""<div style='font-size:0.76em;padding:5px 10px;margin:3px 0;
                     background:rgba(255,215,0,0.06);border-left:3px solid {C['gold']};
                     border-radius:0 6px 6px 0;'>
                  <div style='display:flex;justify-content:space-between;'>
                    <span>{colored(stars_txt, C['gold'])} {colored(zone_name, zn_col)} {Ice(lv['label'])}
                    = {Go(format(lv['price'],'.2f'))}{piv_tag}{near_tag}{imp_tag}</span>
                    <span>{src_tags} Touch:{colored(str(lv['prob'])+'%', p_col)}</span>
                  </div>
                  <div style='font-size:0.8em;color:{C["gray"]};'>
                    Zone: {Go(format(lv.get('zone_low',0),'.2f'))} – {Go(format(lv.get('zone_high',0),'.2f'))}
                    ({lv.get('struct_count',1)} structures)
                  </div>
                </div>""")

        if reliable:
            md(f"<div style='color:{C['cyan']};font-weight:700;font-size:0.82em;margin:8px 0 4px 0;'>"
               f"📊 RELIABLE ({len(reliable)} levels · ★★)</div>")
            for lv in reliable:
                stars_txt = '★' * lv['stars']
                p_col = C['green'] if lv['prob'] >= 55 else C['yellow'] if lv['prob'] >= 30 else C['red']
                piv_tag = ' × ' + colored(lv['piv_match'], C['gold']) if lv.get('piv_match') else ''
                md(f"""<div style='font-size:0.74em;padding:3px 10px;margin:2px 0;border-left:2px solid {C['cyan']};'>
                  {colored(stars_txt, C['gold'])} {Ice(lv['label'])} = {Go(format(lv['price'],'.2f'))}{piv_tag}
                  Touch:{colored(str(lv['prob'])+'%', p_col)}
                </div>""")

        if not golden and not reliable:
            md(f"<div style='color:{C['gray']};font-size:0.78em;'>ไม่พบ confluence zone — รอ structure ใหม่</div>")

        if other:
            with st.expander(f"📋 Single-Structure ({len(other)} levels)"):
                for lv in other:
                    src = ', '.join(lv.get('sources', ['?']))
                    md(f"<div style='font-size:0.7em;'>{Ice(lv['label'])} {Go(format(lv['price'],'.2f'))} [{src}] T:{lv['prob']}%</div>")
    else:
        md(f"<div style='color:{C['gray']};font-size:0.78em;'>Fibonacci: Insufficient swing data</div>")
    st.divider()

    # ★ TD SEQUENTIAL SECTION
    md(f"<div class='section-title'>🔢 TD SEQUENTIAL (DeMark)</div>")
    td_l, td_r = st.columns([1.2, 1])

    with td_l:
        # H4 primary display
        td = td_h4
        # Setup bar visualization
        setup_c = td['setup_count']
        setup_t = td['setup_type']
        cd_c = td['countdown_count']
        cd_t = td['countdown_type']
        sig = td['signal']
        perf = td['perfect']

        # Signal color/icon
        if 'BUY' in sig:
            sig_col = C['green']
            sig_icon = '🟢'
            sig_txt = sig.replace('_', ' ').replace('BUY ', 'BUY Setup ')
        elif 'SELL' in sig:
            sig_col = C['red']
            sig_icon = '🔴'
            sig_txt = sig.replace('_', ' ').replace('SELL ', 'SELL Setup ')
        elif 'NEAR' in sig:
            sig_col = C['yellow']
            sig_icon = '⏳'
            sig_txt = sig.replace('_', ' ').replace('NEAR ', 'ใกล้ ')
        else:
            sig_col = C['gray']
            sig_icon = '⚪'
            sig_txt = 'No Signal'

        # Setup count dots (1-9)
        dots_html = ''
        if setup_c > 0:
            is_buy_setup = 'BUY' in setup_t
            dot_col = C['green'] if is_buy_setup else C['red']
            for j in range(1, 10):
                if j <= setup_c:
                    dots_html += f"<span style='display:inline-block;width:18px;height:18px;border-radius:50%;background:{dot_col};color:#000;font-size:0.65em;text-align:center;line-height:18px;margin:1px;font-weight:700;'>{j}</span>"
                else:
                    dots_html += f"<span style='display:inline-block;width:18px;height:18px;border-radius:50%;background:rgba(255,255,255,0.08);color:{C['gray']};font-size:0.65em;text-align:center;line-height:18px;margin:1px;'>{j}</span>"

        # Countdown dots (1-13) if active
        cd_dots = ''
        if td['active_countdown'] and cd_c > 0:
            cd_col = C['green'] if 'BUY' in cd_t else C['red']
            for j in range(1, 14):
                if j <= cd_c:
                    cd_dots += f"<span style='display:inline-block;width:16px;height:16px;border-radius:3px;background:{cd_col};color:#000;font-size:0.6em;text-align:center;line-height:16px;margin:1px;font-weight:700;'>{j}</span>"
                else:
                    cd_dots += f"<span style='display:inline-block;width:16px;height:16px;border-radius:3px;background:rgba(255,255,255,0.06);color:{C['gray']};font-size:0.6em;text-align:center;line-height:16px;margin:1px;'>{j}</span>"

        perf_tag = colored(' ★PERFECT', C['gold']) if perf else ''

        md(f"""<div class='winter-block' style='border-left:3px solid {sig_col};font-size:0.78em;line-height:1.8;'>
          {Ice('H4 TD Sequential')}<br>
          <div style='font-size:1.1em;margin:4px 0;'>{sig_icon} {colored(sig_txt, sig_col)}{perf_tag}</div>""")

        if dots_html:
            setup_label = 'Buy' if 'BUY' in setup_t else 'Sell'
            md(f"""<div style='margin:4px 0;'>
              {Ice('Setup')} ({setup_label}): {dots_html}
              <span style='color:{sig_col};font-weight:700;margin-left:4px;'>{setup_c}/9</span>
            </div>""")

        if cd_dots:
            cd_label = 'Buy' if 'BUY' in cd_t else 'Sell'
            md(f"""<div style='margin:4px 0;'>
              {Ice('Countdown')} ({cd_label}): {cd_dots}
              <span style='color:{sig_col};font-weight:700;margin-left:4px;'>{cd_c}/13</span>
            </div>""")

        if not dots_html and not cd_dots:
            md(f"<div style='color:{C['gray']};'>ไม่มี Setup/Countdown ที่ active</div>")

        md("</div>")

    with td_r:
        # MTF TD Summary
        md(f"""<div class='winter-block' style='font-size:0.78em;line-height:1.9;
             border-left:3px solid {C["purple"]};'>
          {colored('── TD Multi-TF ──', C['purple'])}<br>""")
        for tf_name in ['H1', 'H4', 'D1']:
            t = td_mtf.get(tf_name, {})
            t_sig = t.get('signal', 'NONE')
            t_setup = t.get('setup_count', 0)
            t_setup_t = t.get('setup_type', 'NONE')
            t_cd = t.get('countdown_count', 0)
            t_perf = t.get('perfect', False)

            if 'BUY' in t_sig:
                tc = C['green']
                te = '🟢'
            elif 'SELL' in t_sig:
                tc = C['red']
                te = '🔴'
            elif 'NEAR' in t_sig:
                tc = C['yellow']
                te = '⏳'
            else:
                tc = C['gray']
                te = '⚪'

            setup_info = ''
            if t_setup > 0:
                s_type = 'B' if 'BUY' in t_setup_t else 'S'
                setup_info = s_type + str(t_setup) + '/9'
            cd_info = ''
            if t.get('active_countdown') and t_cd > 0:
                cd_info = ' CD:' + str(t_cd) + '/13'
            perf_txt = ' ★' if t_perf else ''

            md(f"  {Ice(tf_name)}: {te} {colored(t_sig.replace('_',' '), tc)}"
               f" &nbsp;{Gy(setup_info)}{Gy(cd_info)}{colored(perf_txt, C['gold'])}<br>")

        # Confluence check
        td_sigs = [td_mtf[k].get('signal', 'NONE') for k in ['H1', 'H4', 'D1'] if k in td_mtf]
        td_buy_count = sum(1 for s in td_sigs if 'BUY' in s)
        td_sell_count = sum(1 for s in td_sigs if 'SELL' in s)
        if td_buy_count >= 2:
            md(f"<br>{colored('🔗 TD Confluence: ' + str(td_buy_count) + ' TFs → BUY signal', C['green'])}")
        elif td_sell_count >= 2:
            md(f"<br>{colored('🔗 TD Confluence: ' + str(td_sell_count) + ' TFs → SELL signal', C['red'])}")
        else:
            md(f"<br>{Gy('No TD confluence across TFs')}")

        md("</div>")
    st.divider()


    # ═══════════════════════════════════════════════════════
    # ★ MOVING AVERAGE SYSTEM (EMA + SMA)
    # ═══════════════════════════════════════════════════════
    with st.expander('📋 รายละเอียดเพิ่มเติม (EMA · ICT · Liquidity · VRVP · Volume · Stop Hunt)'):
        md(f"<div class='section-title'>📈 เส้นค่าเฉลี่ย (EMA + SMA)</div>")
        if not ma_sys.get('error'):
            ma_l, ma_r = st.columns([1.2, 1])
            with ma_l:
                # EMA table — single block
                align_col = C['green'] if ma_sys['alignment'] == 'BULL ALIGNED' else C['red'] if ma_sys['alignment'] == 'BEAR ALIGNED' else C['yellow']
                sig_col = C['green'] if 'BUY' in ma_sys['ma_signal'] else C['red'] if 'SELL' in ma_sys['ma_signal'] else C['gray']

                ema_rows = ''
                for p in [9, 21, 50, 200]:
                    e = ma_sys['emas'].get(p)
                    if e:
                        pos_txt = G('▲') if e['above'] else R('▼')
                        slope_txt = G('↑') if e['slope'] == 'UP' else R('↓') if e['slope'] == 'DOWN' else Gy('→')
                        ema_rows += f"&nbsp; {pos_txt} EMA{p} = {Go(format(e['value'],'.2f'))} {slope_txt} Δ{e['dist']:+.2f}<br>"

                sma_rows = ''
                for p in [20, 50, 100, 200]:
                    s = ma_sys['smas'].get(p)
                    if s:
                        pos_txt = G('▲') if s['above'] else R('▼')
                        slope_txt = G('↑') if s['slope'] == 'UP' else R('↓') if s['slope'] == 'DOWN' else Gy('→')
                        sma_rows += f"&nbsp; {pos_txt} SMA{p} = {Go(format(s['value'],'.2f'))} {slope_txt} Δ{s['dist']:+.2f}<br>"

                md(f"""<div class='winter-block' style='font-size:0.74em;line-height:1.7;'>
                  {Ice('── EMA (เส้นถ่วงน้ำหนัก) ──')}<br>
                  {ema_rows}
                  <br>{Ice('── SMA (เส้นเฉลี่ย) ──')}<br>
                  {sma_rows}
                </div>""")

            with ma_r:
                rib_col = C['green'] if ma_sys['ribbon_strength'] == 'WIDE' else C['yellow'] if ma_sys['ribbon_strength'] == 'NORMAL' else C['red']
                sup_txt = f"{ma_sys['nearest_support'][0]} = {Go(format(ma_sys['nearest_support'][1],'.2f'))}" if ma_sys['nearest_support'] else Gy('ไม่มี')
                res_txt = f"{ma_sys['nearest_resist'][0]} = {Go(format(ma_sys['nearest_resist'][1],'.2f'))}" if ma_sys['nearest_resist'] else Gy('ไม่มี')
                sig_thai = {'STRONG BUY':'ซื้อแข็ง','BUY':'ซื้อ','NEUTRAL':'กลาง','SELL':'ขาย','STRONG SELL':'ขายแข็ง'}
                align_thai = {'BULL ALIGNED':'เรียงขาขึ้น','BEAR ALIGNED':'เรียงขาลง','MIXED':'สลับกัน'}
                rib_thai = {'WIDE':'กว้าง (trend แรง)','NORMAL':'ปกติ','TIGHT':'แคบ (เตรียม breakout)'}
                sig_col = C['green'] if 'BUY' in ma_sys['ma_signal'] else C['red'] if 'SELL' in ma_sys['ma_signal'] else C['gray']
                align_col = C['green'] if ma_sys['alignment'] == 'BULL ALIGNED' else C['red'] if ma_sys['alignment'] == 'BEAR ALIGNED' else C['yellow']

                # Block 1: Summary
                md(f"""<div class='winter-block' style='font-size:0.76em;line-height:1.8;'>
                  {Ice('── สรุป MA ──')}<br>
                  {Ice('สัญญาณ:')} {colored(sig_thai.get(ma_sys['ma_signal'],'—'), sig_col)}<br>
                  {Ice('การเรียงตัว:')} {colored(align_thai.get(ma_sys['alignment'],'—'), align_col)}
                  ({G(str(ma_sys['bull_count']))} เหนือ / {R(str(ma_sys['bear_count']))} ใต้)<br>
                  {Ice('Ribbon:')} {colored(rib_thai.get(ma_sys['ribbon_strength'],'') + ' (' + format(ma_sys['ribbon_pct'],'.2f') + '%)', rib_col)}
                </div>""")

                # Block 2: Cross (if any)
                if ma_sys['cross_type'] == 'GOLDEN CROSS':
                    md(f"<div style='background:rgba(0,255,136,0.08);border:1px solid {C['green']};border-radius:6px;padding:6px;font-size:0.76em;'>{colored('✨ Golden Cross → สัญญาณขาขึ้น', C['green'])}</div>")
                elif ma_sys['cross_type'] == 'DEATH CROSS':
                    md(f"<div style='background:rgba(255,68,68,0.08);border:1px solid {C['red']};border-radius:6px;padding:6px;font-size:0.76em;'>{colored('💀 Death Cross → สัญญาณขาลง', C['red'])}</div>")

                # Block 3: S/R
                md(f"""<div style='font-size:0.76em;line-height:1.7;padding:4px 0;'>
                  {Ice('แนวรับ:')} {sup_txt} &nbsp;|&nbsp; {Ice('แนวต้าน:')} {res_txt}
                </div>""")

                # Block 4: Quick Read
                if ma_sys['alignment'] == 'BULL ALIGNED' and ma_sys['above_ema200']:
                    qr = G('ขาขึ้นแข็ง — ซื้อเมื่อย่อถึง EMA21/50')
                elif ma_sys['alignment'] == 'BEAR ALIGNED' and not ma_sys['above_ema200']:
                    qr = R('ขาลงแข็ง — ขายเมื่อดีดถึง EMA21/50')
                elif ma_sys['above_ema50'] and not ma_sys['above_ema200']:
                    qr = Y('ช่วงเปลี่ยนผ่าน — รอ Golden Cross')
                elif not ma_sys['above_ema50'] and ma_sys.get('above_ema200', False):
                    qr = Y('พักตัว — ดูว่ายืนเหนือ EMA200 ได้ไหม')
                else:
                    qr = Gy('สัญญาณผสม — รอให้ชัดก่อน')
                md(f"<div style='font-size:0.76em;padding:4px 0;'>{Ice('อ่านภาพรวม:')} {qr}</div>")

                # Block 5: Reliability (simple text — no table/flex)
                rel_score = 0
                slopes = [ma_sys['emas'][p]['slope'] for p in [9,21,50,200] if p in ma_sys['emas']]
                if ma_sys['alignment'] in ['BULL ALIGNED','BEAR ALIGNED']: rel_score += 30
                elif ma_sys['bull_count'] >= 3 or ma_sys['bear_count'] >= 3: rel_score += 15
                if ma_sys['ribbon_strength'] == 'WIDE': rel_score += 25
                elif ma_sys['ribbon_strength'] == 'NORMAL': rel_score += 15
                if ma_sys['cross_type']: rel_score += 20
                if slopes and (all(s=='UP' for s in slopes) or all(s=='DOWN' for s in slopes)): rel_score += 25
                elif slopes and slopes.count(slopes[0]) >= 3: rel_score += 12

                if rel_score >= 80: rel_g='A'; rel_l='เชื่อถือได้สูง'; rc=C['green']
                elif rel_score >= 60: rel_g='B'; rel_l='เชื่อถือได้'; rc=C['cyan']
                elif rel_score >= 40: rel_g='C'; rel_l='พอใช้ได้'; rc=C['yellow']
                else: rel_g='D'; rel_l='ไม่ชัดเจน'; rc=C['red']

                bar_full = '█' * (rel_score // 5)
                bar_empty = '░' * ((100 - rel_score) // 5)
                md(f"""<div style='font-size:0.76em;padding:4px 0;'>
                  {Ice('ความน่าเชื่อถือ:')}
                  <span style='color:{rc};font-weight:800;font-size:1.2em;'>{rel_g}</span>
                  <span style='color:{rc};'> {rel_score}/100 {rel_l}</span><br>
                  <span style='color:{rc};font-family:monospace;'>{bar_full}</span><span style='color:rgba(255,255,255,0.15);font-family:monospace;'>{bar_empty}</span>
                </div>""")
        else:
            md(f"<div style='color:{C['gray']};font-size:0.78em;'>MA: Insufficient data</div>")
        st.divider()

        # ═══════════════════════════════════════════════════════
        md(f"<div class='section-title'>🏦 ICT ZONES (H4 + D1)</div>")
        near_zones = ict_zones.get('all_near', [])

        if near_zones:
            ict_l, ict_r = st.columns([1.2, 1])
            with ict_l:
                # Zone list — nearest first, max 8
                for i, z in enumerate(near_zones[:8]):
                    z_type = z.get('type', z.get('dir', ''))
                    if z_type in ['FVG', 'IFVG']:
                        z_icon = '🔲' if z_type == 'FVG' else '🔳'
                        z_label = z_type + ' ' + z.get('dir', '')
                    elif z_type in ['DEMAND']:
                        z_icon = '🟩'; z_label = 'DEMAND'
                    elif z_type in ['SUPPLY']:
                        z_icon = '🟥'; z_label = 'SUPPLY'
                    else:
                        # It's an OB
                        if 'high' in z and 'low' in z:
                            z_icon = '🧱'; z_label = z.get('dir', '') + ' OB'
                        else:
                            z_icon = '📍'; z_label = z.get('detail', '')[:20]

                    z_dir = z.get('dir', 'N/A')
                    z_col = C['green'] if z_dir == 'BULL' else C['red'] if z_dir == 'BEAR' else C['gray']
                    z_high = z.get('high', z.get('top', 0))
                    z_low = z.get('low', z.get('bot', 0))
                    z_dist = z.get('dist', 0)
                    z_tf = z.get('tf', 'H4')
                    conf_list = z.get('confluence', [])
                    conf_txt = ', '.join(conf_list[:3]) if conf_list else 'none'
                    conf_stars = '★' * min(z.get('conf_count', 0), 3)

                    # Position relative to price
                    if curr_price > z_high:
                        pos_txt = colored('▼ BELOW', C['green'])  # zone is support below
                    elif curr_price < z_low:
                        pos_txt = colored('▲ ABOVE', C['red'])    # zone is resistance above
                    else:
                        pos_txt = colored('● INSIDE', C['gold'])  # price is in zone!

                    bg_z = 'rgba(0,255,136,0.04)' if z_dir == 'BULL' else 'rgba(255,68,68,0.04)' if z_dir == 'BEAR' else 'rgba(255,255,255,0.02)'

                    md(f"""<div style='font-size:0.74em;padding:5px 10px;margin:2px 0;
                         background:{bg_z};border-left:3px solid {z_col};border-radius:0 6px 6px 0;'>
                      <div style='display:flex;justify-content:space-between;'>
                        <span>{z_icon} {colored(z_label,z_col)} {Gy(z_tf)}</span>
                        <span>{pos_txt} Δ{z_dist:.1f}pts</span>
                      </div>
                      <div style='color:{C["white"]};'>
                        {Go(format(z_low,'.2f'))} – {Go(format(z_high,'.2f'))}
                        {colored(conf_stars, C['gold'])} {Gy(conf_txt)}
                      </div>
                    </div>""")

            with ict_r:
                # Summary counts
                n_fvg = len(ict_zones.get('fvg', []))
                n_ifvg = len(ict_zones.get('ifvg', []))
                n_ob = len(ict_zones.get('ob', []))
                n_demand = len(ict_zones.get('demand', []))
                n_supply = len(ict_zones.get('supply', []))

                # Bull/Bear zone balance
                bull_z = sum(1 for z in near_zones if z.get('dir') == 'BULL')
                bear_z = sum(1 for z in near_zones if z.get('dir') == 'BEAR')
                z_bias = 'BULL DOMINANT' if bull_z > bear_z + 1 else 'BEAR DOMINANT' if bear_z > bull_z + 1 else 'BALANCED'
                z_bias_col = C['green'] if 'BULL' in z_bias else C['red'] if 'BEAR' in z_bias else C['yellow']

                # Highest confluence zone
                best_z = near_zones[0] if near_zones else None
                best_txt = ''
                if best_z:
                    best_txt = (best_z.get('detail', '')[:30] + ' ★' * min(best_z.get('conf_count', 0), 3)
                               + ' (Δ' + format(best_z.get('dist', 0), '.1f') + ')')

                md(f"""<div class='winter-block' style='font-size:0.76em;line-height:1.8;'>
                  {Ice('── ICT Summary ──')}<br>
                  🔲 FVG: {G(str(n_fvg))} | 🔳 IFVG: {G(str(n_ifvg))} | 🧱 OB: {Go(str(n_ob))}<br>
                  🟩 Demand: {G(str(n_demand))} | 🟥 Supply: {R(str(n_supply))}<br>
                  {Ice('Near Zones:')} {Go(str(len(near_zones)))} within 2×ADR<br>
                  {Ice('Zone Bias:')} {colored(z_bias, z_bias_col)}
                  ({G(str(bull_z))} Bull / {R(str(bear_z))} Bear)<br><br>
                  {Ice('★ Best Confluence:')}<br>
                  {Go(best_txt) if best_txt else Gy('N/A')}
                </div>""")
        else:
            md(f"<div style='font-size:0.78em;color:{C['gray']};padding:8px;'>No ICT zones detected within 2× ADR range</div>")

        # ── Liquidity Level Map ──
        liq = ict_zones.get('liquidity', {})
        bsl_list = liq.get('bsl', [])
        ssl_list = liq.get('ssl', [])
        eqh_list = liq.get('eqh', [])
        eql_list = liq.get('eql', [])

        if bsl_list or ssl_list or eqh_list or eql_list:
            md(f"<div class='section-title'>💧 LIQUIDITY LEVELS</div>")
            lq_l, lq_r = st.columns(2)
            with lq_l:
                # Buy-Side Liquidity (above price — where Smart Money hunts buys)
                md(f"""<div class='winter-block' style='font-size:0.74em;line-height:1.75;'>
                  {colored('▲ BUY-SIDE LIQUIDITY (above price)', C['red'])}<br>
                  {Gy('Stops of sellers cluster here → SM targets')}""")
                for b in bsl_list[:5]:
                    str_col = C['gold'] if 'STRONG' in b.get('strength', '') else C['gray']
                    md(f"""<div style='padding:2px 6px;margin:1px 0;border-left:2px solid {C['red']};'>
                      {R(format(b['price'],'.2f'))} Δ{b['dist']:.1f}
                      <span style='color:{str_col};font-size:0.85em;'>{b.get('strength','')}</span>
                    </div>""")
                if not bsl_list:
                    md(f"<div style='color:{C['gray']};'>— none detected above price —</div>")
                # Equal Highs
                if eqh_list:
                    md(f"<br>{colored('═ EQUAL HIGHS (EQH) — STRONG BSL', C['gold'])}")
                    for eh in eqh_list[:3]:
                        md(f"""<div style='padding:2px 6px;border-left:2px solid {C['gold']};'>
                          {Go(format(eh['price'],'.2f'))} ×{eh['count']}
                          {colored(eh['strength'], C['gold'])} Δ{eh['dist']:.1f}
                        </div>""")
                md("</div>")

            with lq_r:
                # Sell-Side Liquidity (below price)
                md(f"""<div class='winter-block' style='font-size:0.74em;line-height:1.75;'>
                  {colored('▼ SELL-SIDE LIQUIDITY (below price)', C['green'])}<br>
                  {Gy('Stops of buyers cluster here → SM targets')}""")
                for s in ssl_list[:5]:
                    str_col = C['gold'] if 'STRONG' in s.get('strength', '') else C['gray']
                    md(f"""<div style='padding:2px 6px;margin:1px 0;border-left:2px solid {C['green']};'>
                      {G(format(s['price'],'.2f'))} Δ{s['dist']:.1f}
                      <span style='color:{str_col};font-size:0.85em;'>{s.get('strength','')}</span>
                    </div>""")
                if not ssl_list:
                    md(f"<div style='color:{C['gray']};'>— none detected below price —</div>")
                # Equal Lows
                if eql_list:
                    md(f"<br>{colored('═ EQUAL LOWS (EQL) — STRONG SSL', C['gold'])}")
                    for el in eql_list[:3]:
                        md(f"""<div style='padding:2px 6px;border-left:2px solid {C['gold']};'>
                          {Go(format(el['price'],'.2f'))} ×{el['count']}
                          {colored(el['strength'], C['gold'])} Δ{el['dist']:.1f}
                        </div>""")
                md("</div>")

            # Nearest target summary
            nearest_bsl = bsl_list[0]['price'] if bsl_list else 0
            nearest_ssl = ssl_list[0]['price'] if ssl_list else 0
            n_eqh = len(eqh_list)
            n_eql = len(eql_list)
            md(f"""<div style='font-size:0.74em;padding:6px 12px;background:rgba(168,218,255,0.03);border-radius:6px;margin-top:4px;'>
              {Ice('Nearest Targets:')}
              {R('BSL ▲ ' + format(nearest_bsl,'.2f'))} (Δ{bsl_list[0]['dist']:.1f}) &nbsp;|&nbsp;
              {G('SSL ▼ ' + format(nearest_ssl,'.2f'))} (Δ{ssl_list[0]['dist']:.1f}) &nbsp;|&nbsp;
              {Go('EQH: ' + str(n_eqh))} · {Go('EQL: ' + str(n_eql))}
            </div>""" if bsl_list and ssl_list else "")

        st.divider()

        # ═══════════════════════════════════════════════════════
        # ★ VRVP — Volume Range Visible Profile
        # ═══════════════════════════════════════════════════════
        md(f"<div class='section-title'>📊 VRVP — Volume Profile (H4)</div>")
        if vrvp['total_vol'] > 0 and vrvp['bins']:
            vp_l, vp_r = st.columns([1.5, 1])
            with vp_l:
                # Horizontal volume bars
                max_pct = max(b['pct'] for b in vrvp['bins']) if vrvp['bins'] else 1
                md(f"<div style='font-size:0.7em;line-height:1.2;'>")
                for b in reversed(vrvp['bins']):  # top to bottom
                    bar_w = int(b['pct'] / max_pct * 100) if max_pct > 0 else 0
                    buy_ratio = b['buy_vol'] / b['total_vol'] * 100 if b['total_vol'] > 0 else 50
                    sell_w = int(bar_w * (100 - buy_ratio) / 100)
                    buy_w = bar_w - sell_w

                    # Color: POC = gold, VA = blue, outside = gray
                    is_poc = abs(b['price_mid'] - vrvp['poc']) < (b['price_high'] - b['price_low'])
                    is_va = vrvp['va_low'] <= b['price_mid'] <= vrvp['va_high']
                    is_hvn = any(abs(h['price_mid'] - b['price_mid']) < 1 for h in vrvp['hvn'])

                    if is_poc:
                        lbl_col = C['gold']; bar_tag = ' ◀ POC'
                    elif is_hvn:
                        lbl_col = C['cyan']; bar_tag = ' HVN'
                    elif is_va:
                        lbl_col = C['ice']; bar_tag = ''
                    else:
                        lbl_col = C['gray']; bar_tag = ''

                    # Price at current level?
                    at_price = b['price_low'] <= curr_price <= b['price_high']
                    price_marker = ' ◀◀ NOW' if at_price else ''

                    md(f"""<div style='display:flex;align-items:center;margin:1px 0;'>
                      <span style='width:65px;text-align:right;color:{lbl_col};font-size:0.9em;'>{b['price_mid']:.1f}</span>
                      <div style='flex:1;display:flex;height:10px;margin:0 4px;border-radius:3px;overflow:hidden;background:rgba(255,255,255,0.03);'>
                        <div style='width:{buy_w}%;background:{C["green"]};'></div>
                        <div style='width:{sell_w}%;background:{C["red"]};'></div>
                      </div>
                      <span style='width:50px;color:{C["gray"]};font-size:0.8em;'>{b['pct']:.1f}%{bar_tag}{colored(price_marker,C['gold'])}</span>
                    </div>""")
                md("</div>")

            with vp_r:
                # POC + VA + HVN summary
                poc_col = C['green'] if curr_price > vrvp['poc'] else C['red']
                poc_dist = round(curr_price - vrvp['poc'], 2)
                va_position = 'INSIDE VA' if vrvp['va_low'] <= curr_price <= vrvp['va_high'] else 'ABOVE VA' if curr_price > vrvp['va_high'] else 'BELOW VA'
                va_col = C['green'] if va_position == 'INSIDE VA' else C['yellow']

                md(f"""<div class='winter-block' style='font-size:0.76em;line-height:1.8;'>
                  {Ice('── VRVP Key Levels ──')}<br>
                  {Go('★ POC')} (Point of Control):<br>
                  &nbsp;&nbsp; {Go(format(vrvp['poc'],'.2f'))} Δ{colored(format(poc_dist,'+.2f'),poc_col)}<br>
                  {Ice('Value Area (70% vol):')}<br>
                  &nbsp;&nbsp; {G('VA High=')} {G(format(vrvp['va_high'],'.2f'))}<br>
                  &nbsp;&nbsp; {R('VA Low=')} {R(format(vrvp['va_low'],'.2f'))}<br>
                  &nbsp;&nbsp; Price: {colored(va_position, va_col)}<br>
                  {Ice('── Key Nodes ──')}<br>""")

                # HVN
                for h in vrvp['hvn'][:3]:
                    md(f"&nbsp;&nbsp; {Cy('HVN')} {Go(format(h['price_mid'],'.2f'))} ({h['pct']:.1f}%)<br>")
                # LVN
                for l in vrvp['lvn'][:3]:
                    md(f"&nbsp;&nbsp; {Gy('LVN')} {Gy(format(l['price_mid'],'.2f'))} ({l['pct']:.1f}%) — low liquidity gap<br>")

                md(f"""<br>{Ice('Trading Logic:')}<br>""")
                if va_position == 'ABOVE VA':
                    md(f"&nbsp;&nbsp; {G('Price > VA High → Bullish breakout')}<br>")
                    md(f"&nbsp;&nbsp; {Gy('POC = pullback target')}<br>")
                elif va_position == 'BELOW VA':
                    md(f"&nbsp;&nbsp; {R('Price < VA Low → Bearish breakdown')}<br>")
                    md(f"&nbsp;&nbsp; {Gy('POC = bounce target')}<br>")
                else:
                    md(f"&nbsp;&nbsp; {Y('Price INSIDE VA → Range/Mean revert')}<br>")
                    md(f"&nbsp;&nbsp; {Gy('Trade toward POC or VA edges')}<br>")
                md("</div>")
        else:
            md(f"<div style='font-size:0.78em;color:{C['gray']};'>VRVP: Insufficient volume data</div>")
        st.divider()

        # ═══════════════════════════════════════════════════════
        # ★ VOLUME MONITOR — Compact Section in Winter Edition
        # ═══════════════════════════════════════════════════════
        md(f"<div class='section-title'>📊 VOLUME MONITOR (M15)</div>")
        _cached_vol_analysis = None  # cache for Exec Summary
        try:
            vol_df = get_tf_data(SYMBOL, 'M15', 100)
            if vol_df is not None and len(vol_df) >= 20:
                vol_df = calc_volume_all(vol_df, mfi_period=14, obv_period=OBV_TREND_PERIOD, spike_mult=VOLUME_SPIKE_MULT)
                vol_analysis = analyze_volume_v2(vol_df)
                _cached_vol_analysis = vol_analysis  # cache

                vol_sig = vol_analysis['signal']
                vol_emoji = '🟢' if vol_sig == 'BUY' else '🔴' if vol_sig == 'SELL' else '⚪'
                vol_col = C['green'] if vol_sig == 'BUY' else C['red'] if vol_sig == 'SELL' else C['gray']
                vol_stars = '⭐' * vol_analysis['stars'] + '☆' * (5 - vol_analysis['stars'])

                vm_l, vm_r = st.columns([1, 1.2])
                with vm_l:
                    md(f"""<div style='text-align:center;padding:10px;background:rgba(0,0,0,0.2);
                         border:2px solid {vol_col};border-radius:10px;'>
                      <div style='font-size:1.8em;'>{vol_emoji}</div>
                      <div style='color:{vol_col};font-size:1.5em;font-weight:700;'>{vol_sig}</div>
                      <div style='font-size:0.9em;margin:4px 0;'>{vol_stars}</div>
                      <div style='color:{C["white"]};font-size:0.82em;'>
                        Buy: {G(format(vol_analysis['buy_pct'],'.1f')+'%')} |
                        Sell: {R(format(vol_analysis['sell_pct'],'.1f')+'%')}
                      </div>
                      <div style='color:{C["gray"]};font-size:0.7em;'>
                        Score: {vol_analysis['buy_score']}/{vol_analysis['max_score']} vs {vol_analysis['sell_score']}/{vol_analysis['max_score']}
                      </div>
                    </div>""")
                    if vol_analysis['exhaustion_note']:
                        md(f"<div style='background:rgba(255,215,0,0.1);border:1px solid {C['gold']};border-radius:6px;padding:6px;margin-top:6px;text-align:center;font-size:0.78em;'>"
                           f"{colored(vol_analysis['exhaustion_note'], C['gold'])}</div>")

                with vm_r:
                    md(f"""<div class='winter-block' style='font-size:0.74em;line-height:1.75;'>
                      {Ice('── Volume Signals (M15) ──')}<br>""")
                    for s in vol_analysis['signals'][:8]:
                        md(f"&nbsp;&nbsp;{s}<br>")
                    md(f"""<br>{Ice('Vol Ratio:')} {Go(format(vol_analysis['volume_ratio'],'.2f'))}x &nbsp;|&nbsp;
                      {Ice('MFI:')} {colored(format(vol_analysis['mfi'],'.1f'), C['green'] if vol_analysis['mfi']<30 else C['red'] if vol_analysis['mfi']>70 else C['white'])}<br>
                      {Ice('CMF:')} {colored(format(vol_analysis['cmf'],'.3f'), C['green'] if vol_analysis['cmf']>0.05 else C['red'] if vol_analysis['cmf']<-0.05 else C['white'])} &nbsp;|&nbsp;
                      {Ice('Delta Mom:')} {colored(format(vol_analysis['delta_momentum'],'.0f'), C['green'] if vol_analysis['delta_momentum']>0 else C['red'])}
                    </div>""")
            else:
                md(f"<div style='color:{C['gray']};font-size:0.78em;'>Volume: Cannot fetch M15 data</div>")
        except Exception as e:
            md(f"<div style='color:{C['gray']};font-size:0.78em;'>Volume: {str(e)[:60]}</div>")
        st.divider()
        sh = stop_hunt
        sh_col = C['red'] if sh['score'] >= 60 else C['yellow'] if sh['score'] >= 40 else C['gray']
        md(f"<div class='section-title'>🎯 STOP HUNT MODULE</div>")
        sh_l, sh_r = st.columns([1.2, 1])
        with sh_l:
            md(f"""<div class='winter-block' style='font-size:0.78em;line-height:1.8;'>
              {Ice('SH')} {colored(str(sh['score']), sh_col)} &nbsp;
              {colored(sh['mode'], sh_col)} &nbsp;|&nbsp; {Ice('Ref:')} {Go(sh['ref'])}<br>
              {colored(sh['detail'], sh_col)}<br>
              {Ice('Fade Target:')} {Go(format(sh['fade_target'],'.2f'))}<br>
              {Ice('LQ')}{Go(str(sh['lq']))} &nbsp;
              {Ice('H')}{Go(str(sh['h']))} &nbsp;
              {Ice('R')}{Go(str(sh['r']))} &nbsp;
              {Ice('C')}{Go(str(sh['c']))}
            </div>""")
        with sh_r:
            rr = rr_guide
            md(f"""<div class='winter-block' style='font-size:0.76em;line-height:1.8;'>
              {Ice('── EXEC STOP / RR GUIDE ──')}<br>
              {Ice('Entry =')} {Go(format(rr['entry'],'.2f'))}<br>
              {G('Long Stop:')} {G(format(rr['long_stop'],'.2f'))} &nbsp; Dist={rr['dist_l']:.2f}<br>
              {R('Short Stop:')} {R(format(rr['short_stop'],'.2f'))} &nbsp; Dist={rr['dist_s']:.2f}<br>
              {Ice('RR (L→R1):')} {Go(format(rr['rr_l_r1'],'.2f'))} &nbsp;|&nbsp;
              {Ice('RR (S→S1):')} {Go(format(rr['rr_s_s1'],'.2f'))}<br>
              {Ice('Δ to R2:')} {Go(format(rr['delta_r2'],'.2f'))} &nbsp;|&nbsp;
              {Ice('Δ to S2:')} {Go(format(rr['delta_s2'],'.2f'))}
            </div>""")
        st.divider()

    # ═══════════════════════════════════════════════════════
    # ★ SCENARIO PLAN A/B/C + BATTLE SUMMARY
    # ═══════════════════════════════════════════════════════
    sc_plan = scenario
    md(f"<div class='section-title'>⚔️ SCENARIO PLAN + BATTLE SUMMARY</div>")
    sc_a, sc_b, sc_c = st.columns(3)

    with sc_a:
        a = sc_plan['a']
        a_tp = ' → '.join([f"{n} {Go(format(p,'.2f'))}" for n,p in a['targets'][:4]])
        md(f"""<div style='border:2px solid {C["green"]};border-radius:8px;padding:10px;font-size:0.74em;line-height:1.7;'>
          {colored('🟢 A: BUY', C['green'])}<br>
          {Ice('เงื่อนไข:')} {a['cond']}<br>
          {Ice('เฟิร์ม:')} {a['confirm']}<br>
          {Ice('เป้า:')} {a_tp}<br>
          {R('ผิดแผน:')} {a['invalidate']}
        </div>""")

    with sc_b:
        b = sc_plan['b']
        b_tp = ' → '.join([f"{n} {Go(format(p,'.2f'))}" for n,p in b['targets'][:4]])
        md(f"""<div style='border:2px solid {C["red"]};border-radius:8px;padding:10px;font-size:0.74em;line-height:1.7;'>
          {colored('🔴 B: SELL / FADE', C['red'])}<br>
          {Ice('เงื่อนไข:')} {b['cond']}<br>
          {Ice('เป้า:')} {b_tp}<br>
          {G('ผิดแผน:')} {b['invalidate']}
        </div>""")

    with sc_c:
        cc = sc_plan['c']
        md(f"""<div style='border:2px solid {C["yellow"]};border-radius:8px;padding:10px;font-size:0.74em;line-height:1.7;'>
          {colored('🟡 C: WAIT', C['yellow'])}<br>
          {Ice('ราคาแกว่งในกรอบ:')}<br>
          {Go(cc['range'])}<br>
          {Gy('ไม่ Buy กลางกรอบ')}<br>
          {Gy('ไม่ Sell กลางกรอบ')}<br>
          {Ice('รอ Break หรือ Reject ก่อน')}
        </div>""")

    # BATTLE SUMMARY
    bb = sc_plan['battle_bias']
    bb_col = C['green'] if bb == 'BUY' else C['red'] if bb == 'SELL' else C['yellow']
    md(f"""<div style='text-align:center;margin-top:8px;padding:10px;border:2px solid {bb_col};border-radius:8px;font-size:0.82em;'>
      {colored('⚔️ BATTLE SUMMARY', bb_col)}<br>
      {G('↑ BUY')} &gt; {mr_ms['MR1']:.2f} (MR1) เป้า {d_piv['R1']:.2f} / {mr_ms['MR2']:.2f} / {d_piv['R2']:.2f} &nbsp;|&nbsp;
      {R('↓ SELL')} Reject หรือ &lt; {d_piv['P']:.2f} (Pivot) เป้า {mr_ms['MS1']:.2f} / {d_piv['S1']:.2f} / {mr_ms['MS2']:.2f} &nbsp;|&nbsp;
      {Y('⏸ WAIT')} {sc_plan['c']['range']}
    </div>""")
    st.divider()

    # ═══════════════════════════════════════════════════════
    # ★ EXECUTIVE SUMMARY — สรุปภาพรวมจากเครื่องมือทั้งหมด
    # ═══════════════════════════════════════════════════════
    md(f"""<div style='background:linear-gradient(135deg,#0d1b2e,#1a0d2e);
         border:2px solid {C["gold"]};border-radius:10px;
         padding:18px 22px;margin-bottom:12px;'>
      <div style='color:{C["gold"]};font-size:1.1em;font-weight:700;letter-spacing:2px;margin-bottom:10px;'>
        📊 EXECUTIVE SUMMARY — สรุปภาพรวม Winter Edition
      </div>""")

    # ── สร้าง scorecard จากทุกเครื่องมือ ──
    tool_scores = []

    # 1. Trend Analysis (weight: 20 — สำคัญสุด)
    trend_bull = trend_dir == 'UP'
    trend_bear = trend_dir == 'DOWN'
    trend_score = 1 if trend_bull else -1 if trend_bear else 0
    trend_text = trend_dir + ' (' + trend_pat + ')'
    tool_scores.append({
        'name': 'Trend H4', 'bias': trend_score, 'detail': trend_text,
        'icon': '📈' if trend_bull else '📉' if trend_bear else '➡️',
        'weight': 20
    })

    # 2. MTF Alignment (weight: 15)
    mtf_up = sum(1 for v in mtf_data.values() if v == 'UP')
    mtf_dn = sum(1 for v in mtf_data.values() if v in ['DOWN', 'DN'])
    mtf_total = len(mtf_data)
    mtf_score = 1 if mtf_up > mtf_dn + 1 else -1 if mtf_dn > mtf_up + 1 else 0
    # Partial: ให้คะแนนแบบ gradient ตามสัดส่วน UP vs DN
    mtf_bull_pct = (mtf_up / mtf_total * 100) if mtf_total > 0 else 50
    mtf_text = str(mtf_up) + ' UP / ' + str(mtf_dn) + ' DN (of ' + str(mtf_total) + ')'
    tool_scores.append({
        'name': 'MTF Trend', 'bias': mtf_score, 'detail': mtf_text,
        'icon': '🗺️', 'weight': 15, 'bull_pct': mtf_bull_pct
    })

    # 3. Prob H/L (weight: 18 — ข้อมูลสถิติ สำคัญมาก)
    prob_score = 1 if p_up > 55 else -1 if p_down > 55 else 0
    prob_text = 'H:' + format(p_up, '.1f') + '% / L:' + format(p_down, '.1f') + '%'
    tool_scores.append({
        'name': 'Prob H/L', 'bias': prob_score, 'detail': prob_text,
        'icon': '🎲', 'weight': 18, 'bull_pct': p_up
    })

    # 4. VWAP Position (weight: 10)
    vwap_above = curr_price > vwap_price
    vwap_score = 1 if vwap_above else -1
    vwap_text = ('Above' if vwap_above else 'Below') + ' VWAP (' + format(vwap_price, '.2f') + ') Dir:' + vwap_dir
    tool_scores.append({
        'name': 'VWAP', 'bias': vwap_score, 'detail': vwap_text,
        'icon': '🌊', 'weight': 10, 'bull_pct': 70 if vwap_above else 30
    })

    # 5. Pivot Position (weight: 12)
    above_pivot = curr_price > d_piv['P']
    piv_score = 1 if above_pivot else -1
    piv_text = ('Above' if above_pivot else 'Below') + ' P=' + format(d_piv['P'], '.2f') + ' Near:' + near_name
    tool_scores.append({
        'name': 'Pivot', 'bias': piv_score, 'detail': piv_text,
        'icon': '📍', 'weight': 12, 'bull_pct': 65 if above_pivot else 35
    })

    # 6. RSI (weight: 8)
    rsi_score = 1 if rsi_v < 35 else -1 if rsi_v > 65 else 0
    rsi_text = format(rsi_v, '.1f')
    if rsi_v < 35: rsi_text += ' (Oversold → Buy)'
    elif rsi_v > 65: rsi_text += ' (Overbought → Sell)'
    else: rsi_text += ' (Neutral)'
    # RSI → bull_pct: RSI 30=80% bull, RSI 50=50%, RSI 70=20%
    rsi_bull = max(5, min(95, 100 - rsi_v))
    tool_scores.append({
        'name': 'RSI(14)', 'bias': rsi_score, 'detail': rsi_text,
        'icon': '📊', 'weight': 8, 'bull_pct': rsi_bull
    })

    # 7. Volatility (weight: 3 — ATLAS standard)
    vr_score = 0
    vr_text = 'VR=' + format(vr_val, '.2f') + ' (' + rw_status + ')'
    if vr_val < 0.5: vr_text += ' → range แคบ ระวัง false break'
    elif vr_val > 1.2: vr_text += ' → volatile สูง โอกาสทะลุ'
    tool_scores.append({
        'name': 'Volatility', 'bias': vr_score, 'detail': vr_text,
        'icon': '⚡', 'weight': 3, 'bull_pct': 50
    })

    # 8. Reach / Chase (weight: 5 — ATLAS anti-chase)
    reach_score = -1 if live_pct > GATE_THR else 0
    reach_text = format(live_pct, '.1f') + '% of ADR'
    if live_pct > GATE_THR: reach_text += ' → CHASE ZONE!'
    elif live_pct > 60: reach_text += ' → เริ่มอิ่มตัว'
    else: reach_text += ' → ยังมี room'
    tool_scores.append({
        'name': 'Reach', 'bias': reach_score, 'detail': reach_text,
        'icon': '🏃', 'weight': 5, 'bull_pct': 50 if live_pct <= GATE_THR else 30
    })

    # 9. Session (weight: 4 — ATLAS session awareness)
    sess_score = 1 if sess_overlap else 0 if sess_active else -1
    sess_text = sess_name + (' · OVERLAP 🔥' if sess_overlap else '')
    tool_scores.append({
        'name': 'Session', 'bias': sess_score, 'detail': sess_text,
        'icon': '🕐', 'weight': 4, 'bull_pct': 50
    })

    # 10. Fib Confluence (weight: 15 — D1+W1 สำคัญ)
    reliable_fib = [lv for lv in fib_levels if lv['stars'] >= 2]
    fib_near = [lv for lv in reliable_fib if abs(curr_price - lv['price']) < adr * 0.15]
    if fib_near:
        fn = fib_near[0]
        if fn['type'] == 'Retrace':
            fib_score = 1 if curr_price > fn['price'] else -1
            fib_bull = 65 if curr_price > fn['price'] else 35
        else:
            fib_score = 1 if fn['price'] > curr_price else -1
            fib_bull = 60 if fn['price'] > curr_price else 40
        fib_text = fn['label'] + ' ★' * fn['stars'] + ' @ ' + format(fn['price'], '.0f') + ' Touch:' + str(fn['prob']) + '%'
    else:
        fib_score = 0
        fib_bull = 50
        fib_text = str(len(reliable_fib)) + ' reliable zones (ไม่มีใกล้ราคาปัจจุบัน)'
    tool_scores.append({
        'name': 'Fib D1+W1', 'bias': fib_score, 'detail': fib_text,
        'icon': '📐', 'weight': 15, 'bull_pct': fib_bull
    })

    # 11. TD Sequential (weight: 12 — reversal detection)
    td_main = td_h4
    td_sig = td_main['signal']
    td_str = td_main['signal_strength']
    if 'BUY' in td_sig:
        td_score = 1
        td_bull = 55 + td_str * 0.4  # max ~91%
    elif 'SELL' in td_sig:
        td_score = -1
        td_bull = 45 - td_str * 0.4  # min ~9%
    else:
        td_score = 0
        td_bull = 50
    td_setup_txt = ''
    if td_main['setup_count'] > 0:
        td_setup_txt = td_main['setup_type'].replace('_SETUP', '') + ' ' + str(td_main['setup_count']) + '/9'
    if td_main['active_countdown']:
        cd_txt = td_main['countdown_type'].replace('_CD', '') + ' ' + str(td_main['countdown_count']) + '/13'
        td_setup_txt += (' + CD:' + cd_txt) if td_setup_txt else ('CD:' + cd_txt)
    if td_main['perfect']:
        td_setup_txt += ' ★PERFECT'
    if not td_setup_txt:
        td_setup_txt = 'No active signal'
    td_detail = td_setup_txt + ' (str:' + str(td_str) + ')'
    tool_scores.append({
        'name': 'TD Sequential', 'bias': td_score, 'detail': td_detail,
        'icon': '🔢', 'weight': 12, 'bull_pct': min(95, max(5, td_bull))
    })

    # 12. ICT Zones (weight: 10 — institutional order flow)
    ict_near = ict_zones.get('all_near', [])
    ict_bull = sum(1 for z in ict_near if z.get('dir') == 'BULL')
    ict_bear = sum(1 for z in ict_near if z.get('dir') == 'BEAR')
    ict_total = len(ict_near)
    if ict_total > 0:
        ict_bull_pct = round(ict_bull / ict_total * 100, 0)
        # Adjust: if price is INSIDE a demand zone → extra bullish
        inside_demand = any(z.get('type') == 'DEMAND' and z.get('low', 0) <= curr_price <= z.get('high', 0) for z in ict_near)
        inside_supply = any(z.get('type') == 'SUPPLY' and z.get('low', 0) <= curr_price <= z.get('high', 0) for z in ict_near)
        if inside_demand: ict_bull_pct = min(85, ict_bull_pct + 20)
        if inside_supply: ict_bull_pct = max(15, ict_bull_pct - 20)
        ict_score = 1 if ict_bull_pct > 60 else -1 if ict_bull_pct < 40 else 0
        ict_detail = str(ict_bull) + ' Bull / ' + str(ict_bear) + ' Bear zones'
        if inside_demand: ict_detail += ' (IN Demand!)'
        elif inside_supply: ict_detail += ' (IN Supply!)'
        best_conf = ict_near[0].get('conf_count', 0) if ict_near else 0
        if best_conf >= 2: ict_detail += ' ★' * min(best_conf, 3)
    else:
        ict_score = 0; ict_bull_pct = 50; ict_detail = 'No zones nearby'

    tool_scores.append({
        'name': 'ICT Zones', 'bias': ict_score, 'detail': ict_detail,
        'icon': '🏦', 'weight': 10, 'bull_pct': max(5, min(95, ict_bull_pct))
    })

    # 13. VRVP — Volume Profile (weight: 8)
    if vrvp['total_vol'] > 0:
        va_position = 'INSIDE' if vrvp['va_low'] <= curr_price <= vrvp['va_high'] else 'ABOVE' if curr_price > vrvp['va_high'] else 'BELOW'
        poc_above = curr_price > vrvp['poc']
        if va_position == 'ABOVE':
            vrvp_score = 1; vrvp_bull = 65
        elif va_position == 'BELOW':
            vrvp_score = -1; vrvp_bull = 35
        else:
            vrvp_score = 1 if poc_above else -1
            vrvp_bull = 55 if poc_above else 45
        vrvp_detail = va_position + ' VA | POC=' + format(vrvp['poc'], '.2f')
    else:
        vrvp_score = 0; vrvp_bull = 50; vrvp_detail = 'No data'
    tool_scores.append({
        'name': 'VRVP', 'bias': vrvp_score, 'detail': vrvp_detail,
        'icon': '📊', 'weight': 8, 'bull_pct': vrvp_bull
    })

    # 14. Volume Monitor (weight: 8) — use cached data from display section
    if _cached_vol_analysis is not None:
        _va = _cached_vol_analysis
        vol_score = 1 if _va['signal'] == 'BUY' else -1 if _va['signal'] == 'SELL' else 0
        vol_bull = _va['buy_pct']
        vol_detail = _va['signal'] + ' (' + format(_va['buy_pct'], '.0f') + '/' + format(_va['sell_pct'], '.0f') + ') ' + '⭐' * _va['stars']
    else:
        vol_score = 0; vol_bull = 50; vol_detail = 'No data'
    tool_scores.append({
        'name': 'Volume', 'bias': vol_score, 'detail': vol_detail,
        'icon': '📊', 'weight': 8, 'bull_pct': max(5, min(95, vol_bull))
    })

    # 15. Moving Average (weight: 10)
    if not ma_sys.get('error'):
        ma_score = 1 if 'BUY' in ma_sys['ma_signal'] else -1 if 'SELL' in ma_sys['ma_signal'] else 0
        ma_bull = ma_sys['ma_bull_pct']
        ma_detail = ma_sys['ma_signal'] + ' | ' + ma_sys['alignment']
        if ma_sys['cross_type']:
            ma_detail += ' | ' + ma_sys['cross_type']
    else:
        ma_score = 0; ma_bull = 50; ma_detail = 'No data'
    tool_scores.append({
        'name': 'MA System', 'bias': ma_score, 'detail': ma_detail,
        'icon': '📈', 'weight': 10, 'bull_pct': max(5, min(95, ma_bull))
    })

    # ══════════════════════════════════════════════════
    # ★ WEIGHTED PROBABILITY CALCULATION
    # ══════════════════════════════════════════════════
    # Institutional adjustment: ลด weight ถ้า sample size น้อย
    # Formula: adj_weight = base_weight × min(1, sqrt(sample_size / 100))
    # Prob H/L ใช้ prob_eligible เป็น sample, อื่นๆ = full weight
    for t in tool_scores:
        if t['name'] == 'Prob H/L' and prob_eligible > 0:
            conf_factor = min(1.0, (prob_eligible / 100) ** 0.5)
            t['weight'] = round(t['weight'] * conf_factor, 1)
            t['detail'] += ' [n=' + str(prob_eligible) + ' cf=' + format(conf_factor, '.2f') + ']'

    total_weight = sum(t['weight'] for t in tool_scores)
    weighted_bull = sum(t.get('bull_pct', 50) * t['weight'] for t in tool_scores) / total_weight if total_weight > 0 else 50
    weighted_bear = 100 - weighted_bull

    # Statistical confidence of the overall score
    # Based on: how many tools agree + sample sizes
    agreement = max(
        sum(1 for t in tool_scores if t.get('bull_pct', 50) > 55),
        sum(1 for t in tool_scores if t.get('bull_pct', 50) < 45)
    )
    stat_conf = round(agreement / len(tool_scores) * 100, 0) if tool_scores else 0
    conf_grade = 'HIGH' if stat_conf >= 70 else 'MED' if stat_conf >= 45 else 'LOW'

    # Count-based
    total_bull = sum(1 for t in tool_scores if t['bias'] > 0)
    total_bear = sum(1 for t in tool_scores if t['bias'] < 0)
    total_neut = sum(1 for t in tool_scores if t['bias'] == 0)
    total_tools = len(tool_scores)

    # Verdict based on weighted %
    if weighted_bull >= 65:
        overall = 'STRONG BUY'
        ov_col = C['green']
        ov_emoji = '🟢🟢'
    elif weighted_bull >= 55:
        overall = 'BUY BIAS'
        ov_col = C['green']
        ov_emoji = '🟢'
    elif weighted_bear >= 65:
        overall = 'STRONG SELL'
        ov_col = C['red']
        ov_emoji = '🔴🔴'
    elif weighted_bear >= 55:
        overall = 'SELL BIAS'
        ov_col = C['red']
        ov_emoji = '🔴'
    else:
        overall = 'NEUTRAL / WAIT'
        ov_col = C['yellow']
        ov_emoji = '⚪'

    # Bull/Bear bar widths
    bull_w = max(2, min(98, round(weighted_bull)))
    bear_w = 100 - bull_w

    # ── Overall verdict + % gauge ──
    conf_g_col = C['green'] if conf_grade == 'HIGH' else C['yellow'] if conf_grade == 'MED' else C['red']
    md(f"""<div style='text-align:center;padding:10px 0 8px 0;'>
        <div style='font-size:2.2em;'>{ov_emoji}</div>
        <div style='color:{ov_col};font-size:1.6em;font-weight:700;'>{overall}</div>
        <div style='font-size:0.75em;color:{conf_g_col};margin-top:4px;'>
          Statistical Confidence: {conf_grade} ({stat_conf:.0f}% tool agreement)
        </div>
      </div>""")

    # ── Probability Gauge Bar ──
    md(f"""<div style='margin:8px 20px 4px 20px;'>
        <div style='display:flex;justify-content:space-between;margin-bottom:4px;'>
          <span style='color:{C["green"]};font-size:1.3em;font-weight:700;'>
            ▲ {weighted_bull:.1f}%
          </span>
          <span style='color:{C["gray"]};font-size:0.78em;'>Weighted Probability</span>
          <span style='color:{C["red"]};font-size:1.3em;font-weight:700;'>
            {weighted_bear:.1f}% ▼
          </span>
        </div>
        <div style='display:flex;height:16px;border-radius:8px;overflow:hidden;
             border:1px solid rgba(255,255,255,0.15);'>
          <div style='width:{bull_w}%;background:linear-gradient(90deg,#004D25,#00FF88);'></div>
          <div style='width:{bear_w}%;background:linear-gradient(90deg,#FF4444,#7A1E1E);'></div>
        </div>
        <div style='display:flex;justify-content:space-between;margin-top:3px;'>
          <span style='color:{C["green"]};font-size:0.72em;'>BULLISH ขาขึ้น</span>
          <span style='color:{C["red"]};font-size:0.72em;'>BEARISH ขาลง</span>
        </div>
      </div>""")

    # ── Count summary ──
    md(f"""<div style='text-align:center;margin:6px 0 10px 0;'>
        <span style='color:{C["gray"]};font-size:0.78em;'>
          เครื่องมือ: {colored(str(total_bull), C['green'])} Bullish ·
          {colored(str(total_bear), C['red'])} Bearish ·
          {colored(str(total_neut), C['yellow'])} Neutral
          ({total_tools} tools · Weighted)
        </span>
      </div>""")

    # ── Tool-by-tool scorecard ──
    sc_l, sc_r = st.columns(2)
    half = (total_tools + 1) // 2
    for col_ref, items in [(sc_l, tool_scores[:half]), (sc_r, tool_scores[half:])]:
        with col_ref:
            for t in items:
                if t['bias'] > 0:
                    dot = colored('● BULL', C['green'])
                    bg = 'rgba(0,255,136,0.06)'
                    bdr = C['green']
                elif t['bias'] < 0:
                    dot = colored('● BEAR', C['red'])
                    bg = 'rgba(255,68,68,0.06)'
                    bdr = C['red']
                else:
                    dot = colored('● NEUT', C['yellow'])
                    bg = 'rgba(255,255,0,0.04)'
                    bdr = C['yellow']
                md(f"""<div style='font-size:0.76em;padding:5px 10px;margin:3px 0;
                     background:{bg};border-left:3px solid {bdr};border-radius:0 6px 6px 0;'>
                  <div style='display:flex;justify-content:space-between;align-items:center;'>
                    <span>{t['icon']} {Ice(t['name'])}</span>
                    <span>{dot}</span>
                  </div>
                  <div style='color:{C["gray"]};font-size:0.88em;margin-top:2px;'>{t['detail']}</div>
                </div>""")

    # ── Key Takeaways ──
    takeaways = []
    if weighted_bull >= 65:
        takeaways.append(colored('✅ ขาขึ้น ' + format(weighted_bull, '.1f') + '% — สัญญาณ Bullish แข็ง (' + str(total_bull) + '/' + str(total_tools) + ' tools)', C['green']))
    elif weighted_bear >= 65:
        takeaways.append(colored('⚠️ ขาลง ' + format(weighted_bear, '.1f') + '% — สัญญาณ Bearish แข็ง (' + str(total_bear) + '/' + str(total_tools) + ' tools)', C['red']))
    elif weighted_bull >= 55:
        takeaways.append(colored('🟢 ขาขึ้นมีโอกาสมากกว่า ' + format(weighted_bull, '.1f') + '% vs ' + format(weighted_bear, '.1f') + '%', C['green']))
    elif weighted_bear >= 55:
        takeaways.append(colored('🔴 ขาลงมีโอกาสมากกว่า ' + format(weighted_bear, '.1f') + '% vs ' + format(weighted_bull, '.1f') + '%', C['red']))
    else:
        takeaways.append(colored('⚪ ทั้งสองฝั่งใกล้เคียง (' + format(weighted_bull, '.1f') + '% vs ' + format(weighted_bear, '.1f') + '%) — ควรรอสัญญาณชัด', C['yellow']))
    if live_pct > GATE_THR:
        takeaways.append(colored('🏃 Chase Gate: ADR ใช้ไปมากแล้ว (' + format(live_pct, '.0f') + '%) ระวังเข้าช้า', C['orange']))
    if sess_overlap:
        takeaways.append(colored('🔥 Session Overlap: Volume สูง โอกาสเคลื่อนไหวแรง', C['gold']))
    if not sess_active:
        takeaways.append(colored('💤 ตลาดปิด: ควรรอ session ถัดไป', C['gray']))
    # News Filter Warning
    if news_status == 'DANGER':
        takeaways.insert(0, colored('⛔ NEWS LOCKOUT: ' + news_msg + ' — ห้ามเปิด order ใหม่!', C['red']))
    elif news_status == 'CAUTION':
        takeaways.append(colored('📰 ' + news_msg, C['yellow']))
    # Volatility Regime Warning
    if vol_regime == 'EXTREME':
        takeaways.append(colored('🌋 Volatility EXTREME (P' + format(adr_pctile,'.0f') + '%) — ลด lot size, ขยาย SL', C['red']))
    elif vol_regime == 'HIGH':
        takeaways.append(colored('📈 Volatility HIGH (P' + format(adr_pctile,'.0f') + '%) — ระวังไส้เทียนยาว', C['yellow']))
    if fib_near:
        fn = fib_near[0]
        takeaways.append(colored('📐 ราคาใกล้ Fib ' + fn['label'] + ' ★' * fn['stars'] + ' — potential reaction zone', C['purple']))
    if vr_val < 0.4:
        takeaways.append(colored('⚡ Volatility ต่ำมาก: ระวัง breakout/ช่วง sideways', C['yellow']))
    # TD Sequential takeaway
    if td_h4['signal_strength'] >= 55:
        td_s = td_h4['signal']
        if 'BUY' in td_s:
            td_msg = '🔢 TD Sequential: ' + td_s.replace('_', ' ') + ' — สัญญาณ exhaustion ขาลง (เตรียม BUY)'
            if td_h4['perfect']: td_msg += ' ★PERFECT'
            takeaways.append(colored(td_msg, C['green']))
        elif 'SELL' in td_s:
            td_msg = '🔢 TD Sequential: ' + td_s.replace('_', ' ') + ' — สัญญาณ exhaustion ขาขึ้น (เตรียม SELL)'
            if td_h4['perfect']: td_msg += ' ★PERFECT'
            takeaways.append(colored(td_msg, C['red']))

    if takeaways:
        md(f"<div style='margin-top:10px;padding:8px 14px;background:rgba(168,218,255,0.04);"
           f"border-radius:6px;border:1px solid rgba(168,218,255,0.15);'>"
           f"<div style='color:{C['ice']};font-weight:700;font-size:0.82em;margin-bottom:4px;'>💡 KEY TAKEAWAYS</div>"
           + "<br>".join(takeaways) + "</div>")

    md("</div>")
    st.divider()

    # ═══════════════════════════════════════════════════════
    # ★ AI DECISION LAYER — Single Score Engine
    # ═══════════════════════════════════════════════════════
    ai_dec = ai_decision_engine(
        tool_scores, weighted_bull, news_status, vol_regime, vol_scale,
        sess_active, sess_overlap, ms, live_pct, GATE_THR,
        trend_dir, conf_grade, curr_price, d_piv, mr_ms, atr_floor
    )

    ai_score = ai_dec['score']
    ai_action = ai_dec['action']
    ai_emoji = ai_dec['action_emoji']
    ai_conf = ai_dec['confidence']
    ai_size = ai_dec['size']
    ai_timing = ai_dec['timing']

    # Score color
    if ai_score >= 30: sc_col = C['green']
    elif ai_score <= -30: sc_col = C['red']
    else: sc_col = C['yellow']

    # Size color
    sz_col = C['green'] if ai_size == 'FULL' else C['yellow'] if ai_size in ['HALF','QUARTER'] else C['gray']

    # Timing color
    tm_col = C['green'] if ai_timing == 'NOW' else C['yellow'] if 'WAIT' in ai_timing else C['red']

    md(f"""<div style='border:3px solid {sc_col};border-radius:12px;
         padding:20px 24px;margin-bottom:12px;background:rgba(10,22,40,0.9);'>
      <div style='color:{C['gold']};font-size:1.2em;font-weight:700;letter-spacing:3px;margin-bottom:12px;text-align:center;'>
        🤖 AI DECISION LAYER
      </div>
      <div style='text-align:center;padding:8px 0;'>
        <div style='font-size:3em;'>{ai_emoji}</div>
        <div style='color:{sc_col};font-size:2.2em;font-weight:800;letter-spacing:2px;'>{ai_action}</div>
        <div style='font-size:1.4em;color:{sc_col};margin:8px 0;'>SCORE: {ai_score:+d}/100</div>
      </div>
    </div>""")

    # Score gauge bar (simple table-based)
    bar_left = max(1, (ai_score + 100) // 2)
    bar_right = 100 - bar_left
    md(f"""<div style='max-width:420px;margin:0 auto 12px auto;'>
      <div style='display:flex;justify-content:space-between;font-size:0.65em;color:{C['gray']};'>
        <span>STRONG SELL -100</span><span>0</span><span>+100 STRONG BUY</span>
      </div>
      <div style='display:flex;height:18px;border-radius:9px;overflow:hidden;'>
        <div style='width:{bar_left}%;background:{C['red'] if ai_score<0 else C['gray']};'></div>
        <div style='width:4px;background:{C['gold']};'></div>
        <div style='width:{bar_right}%;background:{C['green'] if ai_score>0 else C['gray']};'></div>
      </div>
    </div>""")

    # Decision details
    gb = ai_dec['group_bias']
    _gray = C['gray']
    _gold = C['gold']
    md(f"""<div style='display:flex;justify-content:space-around;margin:16px 0;text-align:center;'>
        <div>
          <div style='color:{_gray};font-size:0.7em;'>CONFIDENCE</div>
          <div style='color:{sc_col};font-size:1.5em;font-weight:700;'>{ai_conf}%</div>
        </div>
        <div>
          <div style='color:{_gray};font-size:0.7em;'>SIZE</div>
          <div style='color:{sz_col};font-size:1.5em;font-weight:700;'>{ai_size}</div>
        </div>
        <div>
          <div style='color:{_gray};font-size:0.7em;'>TIMING</div>
          <div style='color:{tm_col};font-size:1.5em;font-weight:700;'>{ai_timing}</div>
        </div>
        <div>
          <div style='color:{_gray};font-size:0.7em;'>CONFLUENCE</div>
          <div style='color:{_gold};font-size:1.5em;font-weight:700;'>×{ai_dec['confluence_mult']:.1f}</div>
        </div>
      </div>""")

    # Group confluence map
    md(f"<div style='font-size:0.72em;margin:8px 0;text-align:center;'>")
    for gname, gbias in gb.items():
        gc = C['green'] if gbias == 'BULL' else C['red'] if gbias == 'BEAR' else C['gray']
        gl = '▲' if gbias == 'BULL' else '▼' if gbias == 'BEAR' else '—'
        md(f"<span style='display:inline-block;padding:3px 10px;margin:2px;border-radius:12px;border:1px solid {gc};color:{gc};font-size:0.9em;'>{gl} {gname}</span>")
    _gray = C['gray']
    md(f"<br><span style='color:{_gray};font-size:0.8em;'>{ai_dec['bull_groups']}/5 Bull · {ai_dec['bear_groups']}/5 Bear</span></div>")

    # Reasons + Penalties
    _red = C['red']
    _white = C['white']
    if ai_dec['penalties']:
        md(f"<div style='margin:8px 0;padding:6px 12px;background:rgba(255,0,0,0.05);border-radius:6px;font-size:0.72em;'>")
        for p in ai_dec['penalties']:
            md(f"<span style='color:{_red};'>{p}</span><br>")
        md("</div>")

    if ai_dec['reasons']:
        md(f"<div style='margin:8px 0;padding:6px 12px;background:rgba(0,255,136,0.03);border-radius:6px;font-size:0.72em;'>")
        for r in ai_dec['reasons']:
            md(f"<span style='color:{_white};'>{r}</span><br>")
        md("</div>")

    md("</div>")
    st.divider()

    # ═══════════════════════════════════════════════════════
    positions = get_positions()
    md(f"<div class='section-title'>📌 POSITIONS ({len(positions)})</div>")
    if positions:
        total_pnl = sum(pos.profit for pos in positions)
        pnl_col = C['green'] if total_pnl >= 0 else C['red']
        md(f"<div style='font-size:0.82em;margin-bottom:6px;'>Total Floating P/L: {colored('$'+format(total_pnl,'.2f'), pnl_col)}</div>")
        for pos in positions:
            pt="BUY" if pos.type==mt5.POSITION_TYPE_BUY else "SELL"; pfl=pos.profit
            pc1,pc2,pc3=st.columns([2,2,1])
            pc1.write(f"#{pos.ticket} **{pt}** {pos.volume}lot @ ${pos.price_open:.2f}")
            pc2.markdown(f"<span style='color:{C['green'] if pfl>=0 else C['red']}'>P/L: ${pfl:.2f}</span>",unsafe_allow_html=True)
            with pc3:
                if st.button("❌",key=f"cls_{pos.ticket}"):
                    r,m=close_pos(pos.ticket); (st.success(m) if r else st.error(m)); time.sleep(1); st.rerun()
    else: md(f"<div style='color:{C['gray']};'>No open positions</div>")
    st.divider()

    # ═══════════════════════════════════════════════════════
    with st.expander('📈 TRADE HISTORY & STATISTICS'):
        # ★ TRADE HISTORY & STATISTICS
        # ═══════════════════════════════════════════════════════
        md(f"<div class='section-title'>📈 TRADE HISTORY & STATISTICS</div>")

        # Reuse trade_stats already calculated above (line ~2697)
        # trade_stats is already available from earlier calc_full_trade_stats call

        if trade_stats['total'] > 0:
            ts_l, ts_r = st.columns([1.2, 1])

            with ts_l:
                # Win/Loss summary bar
                wr = trade_stats['win_rate']
                lr = trade_stats['loss_rate']
                wr_col = C['green'] if wr >= 55 else C['yellow'] if wr >= 45 else C['red']
                net_col = C['green'] if trade_stats['net_pnl'] >= 0 else C['red']

                md(f"""<div class='winter-block' style='font-size:0.76em;line-height:1.8;'>
                  {Ice('── Performance Overview ──')}<br>
                  {Ice('Total Trades:')} {Go(str(trade_stats['total']))} &nbsp;|&nbsp;
                  {G('Win: '+str(trade_stats['wins']))} &nbsp;|&nbsp;
                  {R('Loss: '+str(trade_stats['losses']))} &nbsp;|&nbsp;
                  {Gy('BE: '+str(trade_stats['be']))}<br>
                  <div style='display:flex;height:16px;border-radius:8px;overflow:hidden;margin:6px 0;'>
                    <div style='width:{max(2,wr)}%;background:{C["green"]};display:flex;align-items:center;justify-content:center;font-size:0.65em;color:#000;font-weight:700;'>{wr:.0f}%</div>
                    <div style='width:{max(2,lr)}%;background:{C["red"]};display:flex;align-items:center;justify-content:center;font-size:0.65em;color:#000;font-weight:700;'>{lr:.0f}%</div>
                  </div>
                  {Ice('Net P/L:')} {colored('$'+format(trade_stats['net_pnl'],'.2f'), net_col)} &nbsp;|&nbsp;
                  {G('Profit: $'+format(trade_stats['total_profit'],'.2f'))} &nbsp;|&nbsp;
                  {R('Loss: $'+format(trade_stats['total_loss'],'.2f'))}<br>
                  {Ice('Avg Win:')} {G('$'+format(trade_stats['avg_win'],'.2f'))} &nbsp;|&nbsp;
                  {Ice('Avg Loss:')} {R('$'+format(trade_stats['avg_loss'],'.2f'))}<br>
                  {Ice('Largest Win:')} {G('$'+format(trade_stats['largest_win'],'.2f'))} &nbsp;|&nbsp;
                  {Ice('Largest Loss:')} {R('$'+format(trade_stats['largest_loss'],'.2f'))}
                </div>""")

            with ts_r:
                # Risk metrics
                pf_col = C['green'] if trade_stats['profit_factor'] > 1.5 else C['yellow'] if trade_stats['profit_factor'] > 1 else C['red']
                sh_col = C['green'] if trade_stats['sharpe'] > 1 else C['yellow'] if trade_stats['sharpe'] > 0 else C['red']
                exp_col = C['green'] if trade_stats['expectancy'] > 0 else C['red']

                md(f"""<div class='winter-block' style='font-size:0.76em;line-height:1.8;'>
                  {Ice('── Risk Metrics ──')}<br>
                  {Ice('Win Rate:')} {colored(format(wr,'.1f')+'%', wr_col)}<br>
                  {Ice('Profit Factor:')} {colored(format(trade_stats['profit_factor'],'.2f'), pf_col)}<br>
                  {Ice('Avg R:R:')} {Go(format(trade_stats['avg_rr'],'.2f'))}<br>
                  {Ice('Expectancy:')} {colored('$'+format(trade_stats['expectancy'],'.2f'), exp_col)} per trade<br>
                  {Ice('Sharpe:')} {colored(format(trade_stats['sharpe'],'.2f'), sh_col)}<br>
                  {Ice('Max Drawdown:')} {R('$'+format(trade_stats['max_drawdown'],'.2f'))}<br>
                  {Ice('── Streaks ──')}<br>
                  {G('Max Win Streak:')} {G(str(trade_stats['max_consecutive_wins']))}<br>
                  {R('Max Loss Streak:')} {R(str(trade_stats['max_consecutive_losses']))}<br>
                  {Ice('Avg Duration:')} {Gy(format(trade_stats['avg_duration'],'.0f')+' min')}
                </div>""")

            # ── Per-strategy breakdown (Stage 7+ tagging) ──────────────────────
            _use_paper_log = st.checkbox(
                "Show paper log breakdown",
                value=False, key="per_strat_paper_toggle",
                help="When checked, the per-strategy table reads from "
                     "paper_trade_log.json instead of the live winter_trade_log.json.",
            )
            _ps_log_path = _XT_DEFAULTS.paper_trade_log_file if _use_paper_log else TRADE_LOG_FILE
            _ps_log_label = "PAPER" if _use_paper_log else "LIVE"
            _per_strat = calc_per_strategy_stats(_ps_log_path)
            if len(_per_strat) == 0 and _use_paper_log:
                md(f"<div style='color:{C['gray']};font-size:0.78em;margin-top:6px;'>"
                   f"📄 No paper trades yet. Fire a trade in PAPER mode to populate.</div>")
            elif len(_per_strat) > 1 or (len(_per_strat) == 1 and "default" not in _per_strat):
                # Sort by net PnL desc so the best strategy shows first
                _ranked = sorted(_per_strat.items(),
                                  key=lambda kv: kv[1].get("net_pnl", 0), reverse=True)
                _rows = []
                for _name, _s in _ranked:
                    _net_col = C["green"] if _s["net_pnl"] >= 0 else C["red"]
                    _wr_col = (C["green"] if _s["win_rate"] >= 50
                               else C["yellow"] if _s["win_rate"] >= 35
                               else C["red"])
                    _pf_col = (C["green"] if _s["profit_factor"] >= 1.5
                               else C["yellow"] if _s["profit_factor"] >= 1.0
                               else C["red"])
                    _rows.append(
                        f"<tr>"
                        f"<td style='padding:4px 12px;color:{C['ice']};font-weight:600;'>{_name}</td>"
                        f"<td style='padding:4px 12px;text-align:right;'>{_s['total']}</td>"
                        f"<td style='padding:4px 12px;text-align:right;color:{_wr_col};'>{_s['win_rate']:.1f}%</td>"
                        f"<td style='padding:4px 12px;text-align:right;color:{_net_col};'>${_s['net_pnl']:,.2f}</td>"
                        f"<td style='padding:4px 12px;text-align:right;color:{_pf_col};'>{_s['profit_factor']}</td>"
                        f"<td style='padding:4px 12px;text-align:right;color:{C['red']};'>${_s['max_drawdown']:,.2f}</td>"
                        f"<td style='padding:4px 12px;text-align:right;color:{C['gray']};'>${_s['expectancy']:,.2f}</td>"
                        f"</tr>"
                    )
                md(
                    f"<div style='margin-top:12px;'>"
                    f"<div class='section-title' style='margin-bottom:6px;'>"
                    f"🏷️ PER-STRATEGY BREAKDOWN ({_ps_log_label} log · {len(_per_strat)} strategies)</div>"
                    f"<table style='width:100%;border-collapse:collapse;font-size:0.78em;"
                    f"background:rgba(10,22,40,0.6);border:1px solid rgba(168,218,255,0.2);"
                    f"border-radius:4px;'>"
                    f"<thead><tr style='border-bottom:1px solid rgba(168,218,255,0.3);'>"
                    f"<th style='padding:6px 12px;text-align:left;color:{C['gray']};'>strategy</th>"
                    f"<th style='padding:6px 12px;text-align:right;color:{C['gray']};'>trades</th>"
                    f"<th style='padding:6px 12px;text-align:right;color:{C['gray']};'>WR</th>"
                    f"<th style='padding:6px 12px;text-align:right;color:{C['gray']};'>net PnL</th>"
                    f"<th style='padding:6px 12px;text-align:right;color:{C['gray']};'>PF</th>"
                    f"<th style='padding:6px 12px;text-align:right;color:{C['gray']};'>max DD</th>"
                    f"<th style='padding:6px 12px;text-align:right;color:{C['gray']};'>expectancy</th>"
                    f"</tr></thead><tbody>"
                    + "".join(_rows)
                    + f"</tbody></table>"
                    f"<div style='font-size:0.7em;color:{C['gray']};margin-top:4px;'>"
                    f"Tags: 'dashboard_inline' = the inline FIRE button, 'pipeline' = "
                    f"the 🤖 Fire via Pipeline button, 'backtest' = backtest runs, "
                    f"'default' = untagged historical trades."
                    f"</div></div>"
                )

            # ── Monte Carlo bootstrap (Stage 7+ widget) ────────────────────────
            with st.expander(f"🎲 Monte Carlo Simulation (bootstrap, {_ps_log_label} log)"):
                _mc_c1, _mc_c2, _mc_c3 = st.columns(3)
                _mc_n_sims = _mc_c1.number_input(
                    "Simulations", min_value=100, max_value=100000,
                    value=10000, step=1000,
                    help="Number of bootstrap resamples. More = tighter distribution but slower.",
                )
                _mc_n_trades = _mc_c2.number_input(
                    "Trades per sim (0 = match input)", min_value=0, max_value=2000,
                    value=0, step=10,
                    help="How many trades to resample per simulation. 0 uses the input size, "
                         "i.e. answers 'what could the next N trades look like?' for the same N.",
                )
                _mc_ruin = _mc_c3.number_input(
                    "Ruin threshold ($) (0 = off)", min_value=0, max_value=1000000,
                    value=0, step=500,
                    help="Positive value: count simulations whose minimum equity dipped at-or-below "
                         "-this value. 0 disables the ruin metric.",
                )

                _mc_trades_full = load_log(_ps_log_path)
                _mc_pnls = [t["profit"] for t in _mc_trades_full if "profit" in t]

                if len(_mc_pnls) < 2:
                    st.warning(
                        f"Need at least 2 closed trades in the {_ps_log_label} log to bootstrap; "
                        f"have {len(_mc_pnls)}."
                    )
                else:
                    _mc_ruin_param = float(_mc_ruin) if _mc_ruin > 0 else None
                    _mc_n_trades_param = int(_mc_n_trades) if _mc_n_trades > 0 else None
                    mc = bootstrap_simulation(
                        _mc_pnls, n_trades=_mc_n_trades_param,
                        n_simulations=int(_mc_n_sims),
                        ruin_threshold=_mc_ruin_param, seed=42,
                    )

                    _mean_col = C["green"] if mc["mean_final_pnl"] >= 0 else C["red"]
                    _p5_col = C["red"] if mc["p5_final_pnl"] < 0 else C["green"]
                    _profit_pct_col = (C["green"] if mc["pct_profitable"] >= 60
                                       else C["yellow"] if mc["pct_profitable"] >= 50
                                       else C["red"])

                    # Final-PnL distribution
                    md(
                        f"<div style='margin-top:8px;'><div class='section-title' style='margin-bottom:4px;'>"
                        f"📊 Final-PnL distribution</div>"
                        f"<div style='display:grid;grid-template-columns:repeat(3,1fr);gap:6px;"
                        f"font-size:0.8em;'>"
                        f"<div><span style='color:{C['gray']};'>Mean:</span> "
                        f"<span style='color:{_mean_col};font-weight:700;'>${mc['mean_final_pnl']:,.2f}</span></div>"
                        f"<div><span style='color:{C['gray']};'>Median:</span> ${mc['median_final_pnl']:,.2f}</div>"
                        f"<div><span style='color:{C['gray']};'>Std:</span> ${mc['std_final_pnl']:,.2f}</div>"
                        f"<div><span style='color:{C['gray']};'>P5 (worst):</span> "
                        f"<span style='color:{_p5_col};'>${mc['p5_final_pnl']:,.2f}</span></div>"
                        f"<div><span style='color:{C['gray']};'>P25:</span> ${mc['p25_final_pnl']:,.2f}</div>"
                        f"<div><span style='color:{C['gray']};'>P75:</span> ${mc['p75_final_pnl']:,.2f}</div>"
                        f"<div><span style='color:{C['gray']};'>P95 (best):</span> "
                        f"<span style='color:{C['green']};'>${mc['p95_final_pnl']:,.2f}</span></div>"
                        f"<div><span style='color:{C['gray']};'>P(profit):</span> "
                        f"<span style='color:{_profit_pct_col};font-weight:700;'>{mc['pct_profitable']:.1f}%</span></div>"
                        f"<div><span style='color:{C['gray']};'>P(ruin):</span> "
                        f"<span style='color:{C['red']};'>{mc['pct_ruined']:.1f}%</span></div>"
                        f"</div></div>"
                    )

                    # Max-DD distribution
                    md(
                        f"<div style='margin-top:10px;border-top:1px solid rgba(168,218,255,0.15);"
                        f"padding-top:8px;'><div class='section-title' style='margin-bottom:4px;'>"
                        f"📉 Max-Drawdown distribution</div>"
                        f"<div style='display:flex;gap:24px;font-size:0.8em;'>"
                        f"<div><span style='color:{C['gray']};'>Mean:</span> ${mc['mean_max_dd']:,.2f}</div>"
                        f"<div><span style='color:{C['gray']};'>P50:</span> ${mc['p50_max_dd']:,.2f}</div>"
                        f"<div><span style='color:{C['gray']};'>P95 (severe):</span> "
                        f"<span style='color:{C['red']};'>${mc['p95_max_dd']:,.2f}</span></div>"
                        f"<div><span style='color:{C['gray']};'>P99 (rare):</span> "
                        f"<span style='color:{C['red']};'>${mc['p99_max_dd']:,.2f}</span></div>"
                        f"</div></div>"
                    )

                    # VaR / CVaR
                    md(
                        f"<div style='margin-top:8px;font-size:0.8em;'>"
                        f"<span style='color:{C['gray']};'>VaR<sub>95</sub>:</span> "
                        f"<b style='color:{C['red']};'>${mc['var_95']:,.2f}</b>"
                        f" &nbsp; · &nbsp; "
                        f"<span style='color:{C['gray']};'>CVaR<sub>95</sub> (expected shortfall):</span> "
                        f"<b style='color:{C['red']};'>${mc['cvar_95']:,.2f}</b>"
                        f"</div>"
                    )

                    md(
                        f"<div style='font-size:0.7em;color:{C['gray']};margin-top:6px;'>"
                        f"Bootstrapped {mc['n_simulations']:,} simulations of "
                        f"{mc['n_trades_per_sim']} trades each, resampled from "
                        f"{len(_mc_pnls)} closed trades in the {_ps_log_label} log (seed=42, "
                        f"reproducible). Adjust controls above to change parameters."
                        f"</div>"
                    )

            # Trade Journal (last trades)
            with st.expander(f"📋 Trade Journal (last {min(20, len(trade_stats['trades']))} trades)"):
                recent_trades = list(reversed(trade_stats['trades'][-20:]))  # newest first
                if recent_trades:
                    for t in recent_trades:
                        r = t.get('result', 'N/A')
                        r_icon = '🟢' if r == 'WIN' else '🔴' if r == 'LOSS' else '⚪'
                        r_col = C['green'] if r == 'WIN' else C['red'] if r == 'LOSS' else C['gray']
                        profit = t.get('profit', 0)
                        side = t.get('signal', t.get('type', '?'))
                        entry = t.get('entry', t.get('price', 0))
                        close_p = t.get('close', t.get('price', 0))
                        ts = t.get('ts_close', t.get('time', t.get('ts', '')))
                        ticket = t.get('ticket', '-')
                        lot = t.get('lot', t.get('volume', 0))
                        dur = t.get('duration_min', 0)

                        md(f"""<div style='display:flex;justify-content:space-between;padding:4px 8px;
                             margin:2px 0;border-left:3px solid {r_col};font-size:0.73em;
                             background:rgba(255,255,255,0.02);border-radius:0 4px 4px 0;'>
                          <span>{r_icon} #{ticket} {colored(side, r_col)} {lot}lot</span>
                          <span>E:{entry:.2f} → C:{close_p:.2f}</span>
                          <span style='color:{r_col};font-weight:700;'>${profit:.2f}</span>
                          <span style='color:{C["gray"]};'>{ts[-8:] if len(str(ts))>8 else ts}</span>
                        </div>""")
                else:
                    md(f"<span style='color:{C['gray']};'>No closed trades</span>")

            # Equity Curve (simple text-based)
            if len(trade_stats['trades']) >= 3:
                with st.expander("📊 Equity Curve"):
                    equity = [0]
                    for t in trade_stats['trades']:
                        equity.append(equity[-1] + t.get('profit', 0))
                    # Simple sparkline
                    peak = max(equity) if equity else 0
                    low = min(equity) if equity else 0
                    rng = peak - low if peak != low else 1
                    bars_html = '<div style="display:flex;align-items:flex-end;height:60px;gap:1px;">'
                    for e in equity[1:]:
                        h = max(2, int((e - low) / rng * 55))
                        bar_col = C['green'] if e >= 0 else C['red']
                        bars_html += f"<div style='width:6px;height:{h}px;background:{bar_col};border-radius:1px;'></div>"
                    bars_html += '</div>'
                    md(bars_html)
                    md(f"<div style='font-size:0.7em;color:{C['gray']};'>Peak: ${peak:.2f} | Low: ${low:.2f} | Current: ${equity[-1]:.2f}</div>")

        else:
            md(f"<div style='color:{C['gray']};font-size:0.82em;padding:10px;'>ยังไม่มีประวัติเทรด — ระบบจะเริ่มบันทึกเมื่อ EXECUTE + CLOSE ออเดอร์</div>")


    if auto_refresh:
        try:
            from streamlit_autorefresh import st_autorefresh
            st_autorefresh(interval=30000, limit=None, key="auto_refresh_timer")
        except ImportError:
            # Fallback: ใช้ st.empty() + rerun (ดีกว่า time.sleep)
            import time as _time
            _time.sleep(30); st.rerun()
