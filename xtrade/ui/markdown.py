"""UI team — streamlit markdown shim with HTML enabled."""
from __future__ import annotations

import streamlit as st


def md(html):
    """Render raw HTML via streamlit.markdown with unsafe_allow_html=True."""
    st.markdown(html, unsafe_allow_html=True)
