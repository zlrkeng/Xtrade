"""Structure dashboard panel (Phase 3, Thrust 2).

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
    """Structure panel."""
    # ── from the unified Analysis ──
    curr_price = a.curr_price
    adr = a.adr
    fib_levels = a.fib_levels
    fib_swings = a.fib_swings
    td_h4 = a.td_h4
    td_mtf = a.td_mtf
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
