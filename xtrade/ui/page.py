"""Streamlit page chrome — config + global CSS.

Extracts the ~30 lines of inline ``st.set_page_config`` + ``st.markdown``
CSS that used to sit at the top of ``app.py``. Pure presentation; never
touches Quant or Risk modules.
"""
from __future__ import annotations

from xtrade.ui.palette import C


_PAGE_CONFIG = dict(
    page_title="GOLD AI PRO v4.1",
    layout="wide",
    page_icon="⚡",
)


_GLOBAL_CSS_TEMPLATE = """
<style>
  @import url('https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;700&display=swap');
  html,body,[data-testid="stAppViewContainer"]{{background:{bg} !important;font-family:'JetBrains Mono',monospace;}}
  .main,.block-container{{background:{bg} !important;padding-top:5px;}}
  h1,h2,h3,h4,h5,h6,p,label,span,div{{color:{white};}}
  .stMetric{{background:rgba(168,218,255,0.07);border-radius:6px;border:1px solid rgba(168,218,255,0.25);padding:6px;}}
  .stButton>button{{background:#0d1b2e;color:{ice};border:1px solid {ice};border-radius:5px;font-weight:bold;}}
  .stButton>button:hover{{background:{ice};color:#000;}}
  .winter-block{{background:rgba(168,218,255,0.05);border-left:3px solid {ice};padding:10px 16px;border-radius:4px;font-size:0.82em;line-height:1.6;}}
  .hint-buy{{background:rgba(0,255,136,0.12);border-left:3px solid {green};padding:10px 16px;border-radius:4px;}}
  .hint-sell{{background:rgba(255,68,68,0.12);border-left:3px solid {red};padding:10px 16px;border-radius:4px;}}
  .hint-wait{{background:rgba(168,218,255,0.08);border-left:3px solid {yellow};padding:10px 16px;border-radius:4px;}}
  .section-title{{color:{ice};font-size:0.9em;font-weight:700;letter-spacing:1px;text-transform:uppercase;}}
  .fix-tag{{display:inline-block;background:rgba(255,215,0,0.15);border:1px solid {gold};border-radius:3px;padding:1px 6px;font-size:0.65em;color:{gold};margin-left:4px;vertical-align:middle;}}
  .quality-bar{{height:6px;border-radius:3px;margin-top:4px;}}
  [data-testid="stSidebar"]{{background:#080d18 !important;}}
  .vol-buy-signal{{background:rgba(0,255,136,0.15);border:2px solid {buy};border-radius:10px;padding:15px;text-align:center;}}
  .vol-sell-signal{{background:rgba(255,68,68,0.15);border:2px solid {sell};border-radius:10px;padding:15px;text-align:center;}}
  .vol-neutral-signal{{background:rgba(255,255,0,0.1);border:2px solid {neutral};border-radius:10px;padding:15px;text-align:center;}}
  .indicator-box{{background:rgba(0,200,255,0.05);border-left:3px solid {cyan};padding:10px 15px;border-radius:5px;margin:5px 0;}}
</style>
"""


def render_css() -> str:
    """Return the global CSS string (palette-substituted). Pure function —
    no Streamlit import, so this is testable in isolation."""
    return _GLOBAL_CSS_TEMPLATE.format(**C)


def apply_page_config_and_css() -> None:
    """Call ``st.set_page_config`` + inject CSS. Idempotent per Streamlit
    rerun (Streamlit guards against repeated set_page_config calls)."""
    import streamlit as st
    try:
        st.set_page_config(**_PAGE_CONFIG)
    except Exception:
        # Streamlit raises if set_page_config is called twice in the same
        # script run; a duplicate call shouldn't crash the page.
        pass
    st.markdown(render_css(), unsafe_allow_html=True)
