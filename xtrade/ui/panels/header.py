"""Top metrics header panel.

The first panel extracted from the app.py monolith — establishes the pattern
every other panel follows: a pure ``render(a: Analysis)`` that reads computed
fields and emits widgets, with zero recomputation.
"""
from __future__ import annotations

from xtrade.quant.analysis import Analysis


def render_header(a: Analysis) -> None:
    """Price / hint / ATR / ADR / confidence strip. Mirrors legacy app.py 651-657."""
    import streamlit as st
    from xtrade.ui.palette import C

    c1, c2, c3, c4, c5 = st.columns([2, 2, 1.5, 1.5, 1.5])
    c1.metric("💰 GOLD", f"${a.curr_price:,.2f}",
              delta=f"{a.curr_price - a.df_h4.iloc[-2]['close']:+.2f}")
    hint_color = (C['green'] if a.hint == 'BUY'
                  else C['red'] if a.hint == 'SELL' else C['yellow'])
    c2.markdown(
        f"<div style='text-align:center;padding:6px;'>"
        f"<div style='color:{C['gray']};font-size:0.7em;'>HINT</div>"
        f"<div style='color:{hint_color};font-size:2em;font-weight:700;'>{a.hint}</div>"
        f"<div style='color:{C['gray']};font-size:0.65em;'>{a.hint_detail}</div></div>",
        unsafe_allow_html=True)
    c3.metric("📊 ATR D1", f"${a.atr_d1_val:.2f}")
    c4.metric("📈 ADR(5)", f"${a.adr:.2f}", delta=f"P{a.adr_pctile:.0f}%")
    c5.metric("🎯 Conf", f"{a.confidence}%", delta=f"B:{a.bull_sc}/S:{a.bear_sc}")
    st.divider()
