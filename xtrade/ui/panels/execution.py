"""Execution dashboard panel (Phase 3, Thrust 2).

Pure renderer over the unified Analysis ``a`` and PanelContext ``ctx``.
Body is verbatim from the former analytics.py monolith."""
from __future__ import annotations

import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
from datetime import datetime, timedelta

from xtrade.ui.palette import C
from xtrade.ui.colors import colored, G, R, Cy, Y, Go, Ice, Gy
from xtrade.ui.markdown import md
from xtrade.quant.signals import gen_quick_edge, gen_one_line_summary
from xtrade.quant.probability import calc_prob_accuracy
from xtrade.quant.decision import ai_decision_engine
from xtrade.risk.metrics import calc_per_strategy_stats
from xtrade.risk.monte_carlo import bootstrap_simulation
from xtrade.quant.volume import calc_volume_all
from xtrade.engineering.persistence import load_log
from xtrade.config import DEFAULTS as _XT_DEFAULTS
import time
import MetaTrader5 as mt5
from xtrade.quant.analysis import Analysis
from xtrade.ui.panels.context import PanelContext


def render(a: Analysis, ctx: PanelContext) -> None:
    """Execution panel."""
    # ── from the unified Analysis ──
    curr_price = a.curr_price
    d_piv = a.d_piv
    mr_ms = a.mr_ms
    adr = a.adr
    adr_pctile = a.adr_pctile
    vr_val = a.vr_val
    rw_status = a.rw_status
    vol_regime = a.vol_regime
    vol_scale = a.vol_scale
    vwap_price = a.vwap_price
    vwap_dir = a.vwap_dir
    atr_floor = a.atr_floor
    live_pct = a.live_pct
    prob_eligible = a.prob_eligible
    p_up = a.p_up
    p_down = a.p_down
    trend_dir = a.trend_dir
    trend_pat = a.trend_pat
    ms = a.ms
    mtf_data = a.mtf_data
    rsi_v = a.rsi_v
    sess_active = a.sess_active
    sess_overlap = a.sess_overlap
    sess_name = a.sess_name
    near_name = a.near_name
    news_status = a.news_status
    news_msg = a.news_msg
    fib_levels = a.fib_levels
    td_h4 = a.td_h4
    ma_sys = a.ma_sys
    ict_zones = a.ict_zones
    vrvp = a.vrvp
    scenario = a.scenario
    # ── from the dashboard context ──
    GATE_THR = ctx.GATE_THR
    get_positions = ctx.get_positions
    _cached_vol_analysis = ctx.cached_vol_analysis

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
