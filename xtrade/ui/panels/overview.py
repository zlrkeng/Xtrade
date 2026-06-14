"""Overview dashboard panel(s) (Phase 3, Thrust 2).

Pure renderer: reads the unified Analysis ``a`` and the PanelContext
``ctx``; no market computation. Body is verbatim from app.py."""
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
    """Overview panel(s). Extracted verbatim from the app.py monolith."""
    # ── from the unified Analysis ──
    winter = a.winter
    d_piv = a.d_piv
    mr_ms = a.mr_ms
    adr = a.adr
    adr_pctile = a.adr_pctile
    atr_val = a.atr_val
    atr_d1_val = a.atr_d1_val
    vr_val = a.vr_val
    rw_val = a.rw_val
    rw_status = a.rw_status
    vol_regime = a.vol_regime
    vol_scale = a.vol_scale
    vwap_price = a.vwap_price
    vwap_delta = a.vwap_delta
    vwap_b1u = a.vwap_b1u
    vwap_b1d = a.vwap_b1d
    vwap_b2u = a.vwap_b2u
    vwap_b2d = a.vwap_b2d
    vwap_zone = a.vwap_zone
    vwap_dir = a.vwap_dir
    long_stop = a.long_stop
    short_stop = a.short_stop
    atr_floor = a.atr_floor
    buf_r2 = a.buf_r2
    buf_s2 = a.buf_s2
    delta_r2 = a.delta_r2
    delta_s2 = a.delta_s2
    cl_pct = a.cl_pct
    used_pct = a.used_pct
    live_pct = a.live_pct
    probs = a.probs
    p_up = a.p_up
    p_down = a.p_down
    bias = a.bias
    live_probs = a.live_probs
    trend_dir = a.trend_dir
    trend_pat = a.trend_pat
    ms = a.ms
    mtf_data = a.mtf_data
    bull_sc = a.bull_sc
    bear_sc = a.bear_sc
    rsi_v = a.rsi_v
    hint = a.hint
    hint_detail = a.hint_detail
    conf_label = a.conf_label
    context_str = a.context_str
    sess_active = a.sess_active
    sess_overlap = a.sess_overlap
    sess_name = a.sess_name
    sess_tag = a.sess_tag
    u_step = a.u_step
    d_step = a.d_step
    near_name = a.near_name
    time_status = a.time_status
    news_status = a.news_status
    news_msg = a.news_msg
    chase_on = a.chase_on
    adaptive_on = a.adaptive_on
    entry_ref = a.entry_ref
    scenario = a.scenario
    # ── from the dashboard context ──
    K_FLOOR = ctx.K_FLOOR
    GATE_THR = ctx.GATE_THR
    SWING_ORDER = ctx.SWING_ORDER
    hit_wins = ctx.hit_wins
    hit_total = ctx.hit_total
    hit_rate = ctx.hit_rate
    risk_m = ctx.risk_m
    defs_str = ctx.defs_str
    hint_color = ctx.hint_color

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
