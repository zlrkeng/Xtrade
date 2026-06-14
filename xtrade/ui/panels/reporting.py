"""Reporting dashboard panel(s) (Phase 3, Thrust 2).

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
    """Reporting panel(s). Extracted verbatim from the app.py monolith."""
    # ── from the dashboard context ──
    TRADE_LOG_FILE = ctx.TRADE_LOG_FILE
    auto_refresh = ctx.auto_refresh
    trade_stats = ctx.trade_stats
    positions = ctx.positions
    close_pos = ctx.close_pos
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
