"""Analytics dashboard panel(s) (Phase 3, Thrust 2).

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
    """Analytics panel(s). Extracted verbatim from the app.py monolith."""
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
    fib_swings = a.fib_swings
    td_h4 = a.td_h4
    td_mtf = a.td_mtf
    ma_sys = a.ma_sys
    ict_zones = a.ict_zones
    vrvp = a.vrvp
    stop_hunt = a.stop_hunt
    rr_guide = a.rr_guide
    scenario = a.scenario
    # ── from the dashboard context ──
    SYMBOL = ctx.SYMBOL
    GATE_THR = ctx.GATE_THR
    OBV_TREND_PERIOD = ctx.OBV_TREND_PERIOD
    VOLUME_SPIKE_MULT = ctx.VOLUME_SPIKE_MULT
    get_positions = ctx.get_positions
    analyze_volume_v2 = ctx.analyze_volume_v2
    get_tf_data = ctx.get_tf_data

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
