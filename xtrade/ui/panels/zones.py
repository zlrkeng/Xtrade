"""Zones dashboard panel (Phase 3, Thrust 2).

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
    """Zones panel."""
    # ── from the unified Analysis ──
    curr_price = a.curr_price
    ma_sys = a.ma_sys
    ict_zones = a.ict_zones
    vrvp = a.vrvp
    stop_hunt = a.stop_hunt
    rr_guide = a.rr_guide
    # ── from the dashboard context ──
    SYMBOL = ctx.SYMBOL
    OBV_TREND_PERIOD = ctx.OBV_TREND_PERIOD
    VOLUME_SPIKE_MULT = ctx.VOLUME_SPIKE_MULT
    analyze_volume_v2 = ctx.analyze_volume_v2
    get_tf_data = ctx.get_tf_data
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
