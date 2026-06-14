"""Probability dashboard panel(s) (Phase 3, Thrust 2).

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
    """Probability panel(s). Extracted verbatim from the app.py monolith."""
    # ── from the unified Analysis ──
    curr_price = a.curr_price
    d_piv = a.d_piv
    mr_ms = a.mr_ms
    probs = a.probs
    prob_counts = a.prob_counts
    prob_eligible = a.prob_eligible
    prob_total = a.prob_total
    step_probs_rolling = a.step_probs_rolling
    step_probs_touch = a.step_probs_touch
    p_up = a.p_up
    p_down = a.p_down
    mx_probs = a.mx_probs
    mx_eligible = a.mx_eligible
    mx_steps = a.mx_steps
    mx_step_touch = a.mx_step_touch
    mx_up = a.mx_up
    mx_down = a.mx_down
    # ── from the dashboard context ──
    LOOKBACK = ctx.LOOKBACK
    ADR_CV = ctx.ADR_CV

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
