"""Streamlit sidebar — settings, risk limits, emergency halt, compliance.

Returns a :class:`SidebarState` dataclass with every value the rest of the
dashboard needs. Pure UI: never imports from Quant. Risk + Portfolio
imports are necessary because the sidebar surfaces compliance status,
kill-switch buttons, and the force-flat panel.

The previous inline block in ``app.py`` mutated module-level globals
(SYMBOL, MODE, LOOKBACK, ...) directly. After extraction, the orchestrator
reads ``state = render_sidebar()`` and re-publishes those into globals,
which keeps the rest of the long ``app.py`` body unchanged.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from xtrade.config import DEFAULTS
from xtrade.portfolio import compliance as _compliance
from xtrade.risk.kill_switch import (
    clear_persistent_override,
    clear_runtime_override,
    force_flat_all,
    is_persistent_override_active,
)
from xtrade.ui.colors import G, R, Cy, Y, Go, Ice, Gy
from xtrade.ui.markdown import md
from xtrade.ui.palette import C


@dataclass
class SidebarState:
    """Snapshot of every sidebar control. Used by ``app.py`` to update
    globals and propagate into ``xtrade.config.DEFAULTS``."""
    symbol: str
    prob_symbol: str
    mode: str                       # LIVE | PAPER
    lookback: int
    k_floor: float
    account_balance: float
    risk_percent: float
    gate_thr: int
    adr_cv: float
    cz_threshold: float
    swing_order: int
    vrvp_bins: int
    auto_refresh: bool
    max_daily_loss: float
    max_consec_losses: int
    max_concurrent_positions: int
    manual_kill_switch: bool
    compliance_preset: str
    compliance_allow: bool


def _compliance_presets(symbol: str):
    """Return the {label: builder} dict the sidebar exposes."""
    return {
        "Permissive (allow all)": lambda s: _compliance.ComplianceRules(),
        "London-NY hours (07-22 UTC)": lambda s: _compliance.london_ny_hours(),
        "London only (07-16 UTC)": lambda s: _compliance.london_only(),
        "NY only (13-22 UTC)": lambda s: _compliance.ny_only(),
        "Gold only (whitelist)": lambda s: _compliance.gold_only(),
        "Forex majors only (whitelist)": lambda s: _compliance.forex_majors_only(),
        f"Conservative ({symbol} + London-NY + Mon-Fri + 5/day)":
            lambda s: _compliance.conservative_default(s, max_trades_per_day=5),
    }


def _render_settings_block(default_symbol: str) -> tuple:
    import streamlit as st
    md(f"<div style='color:{C['cyan']};font-weight:700;margin-bottom:4px;'>⚙️ SETTINGS</div>")
    symbol_input = st.text_input("Symbol (Trade/Price)", value=default_symbol)
    symbol = symbol_input.strip()
    mode = st.radio(
        "Execution Mode",
        options=["LIVE", "PAPER"], index=0, horizontal=True,
        help="LIVE = orders sent to MT5. PAPER = SimulatedBroker writes to "
             "paper_trade_log.json; kill switch + exposure cap still run "
             "against the paper log.",
    )
    md(f"<div style='color:{C['ice']};font-size:0.8em;font-weight:700;'>Winter Options</div>")
    lookback = st.slider("Lookback (bars)", 1, 500, 250)
    k_floor = st.slider("ATR K-Floor", 0.5, 3.0, 1.0, 0.1)
    account_balance = st.number_input("Account Balance ($)", value=10000, step=1000)
    risk_percent = st.slider("Risk %", 0.5, 5.0, 1.0, 0.1)
    gate_thr = st.slider("Chase Gate (%)", 20, 100, 50)
    adr_cv = st.slider("ADR Filter cv", 0.0, 2.0, 1.0, 0.1)
    cz_threshold = st.slider("CZ Threshold", 1.0, 20.0, 6.0, 0.5)
    swing_order = st.slider("Swing Order (Nova HL)", 5, 30, 20)
    vrvp_bins = st.slider("VRVP Bins", 10, 50, 24)
    auto_refresh = st.checkbox("🔄 Auto Refresh (30s)", value=False)
    return (symbol, mode, lookback, k_floor, float(account_balance),
            risk_percent, gate_thr, adr_cv, cz_threshold, swing_order,
            vrvp_bins, auto_refresh)


def _render_risk_limits_block(account_balance: float,
                               risk_percent: float) -> tuple:
    import streamlit as st
    md(f"<div style='color:{C['red']};font-weight:700;margin-bottom:4px;'>🚫 RISK LIMITS</div>")
    default_daily = round(account_balance * risk_percent * 3.0 / 100.0, 2)
    max_daily_loss = st.number_input(
        "Max Daily Loss ($)", min_value=0.0, value=float(default_daily), step=10.0,
        help="Trip kill switch when today's realized PnL drops to -this value. "
             "Default = 3× per-trade risk budget.",
    )
    max_consec_losses = st.slider(
        "Max Consecutive Losses", 2, 10, 4,
        help="Trip kill switch when the last N closed trades were all losses.",
    )
    max_concurrent_positions = st.slider(
        "Max Concurrent Positions", 1, 10, 3,
        help="Reject new orders when this many positions are already open on "
             "the active symbol.",
    )
    manual_kill_switch = st.checkbox(
        "🔴 Manual Kill Switch (halt all new orders)", value=False,
        help="When checked, all execute_trade calls are rejected with a "
             "kill-switch message.",
    )
    return (max_daily_loss, max_consec_losses,
            max_concurrent_positions, manual_kill_switch)


def _render_emergency_halt_block(mode: str, symbol: str) -> None:
    import streamlit as st
    md(f"<div style='color:{C['red']};font-size:0.75em;margin-top:6px;'>⚡ Emergency halt</div>")
    tripped, _ = is_persistent_override_active()
    if st.button(
        "🔴 FORCE FLAT (close all + halt)", use_container_width=True,
        help="Closes every open position in the current MODE (LIVE or PAPER) "
             "and sets a persistent override that survives Streamlit restarts. "
             "Use 'Clear Override' to resume.",
    ):
        result = force_flat_all(mode=mode, symbol=symbol,
                                  reason="Manual force-flat from sidebar")
        st.warning(result["summary"])
        for r_ in result["closed"]:
            prefix = "✓" if r_["ok"] else "✗"
            st.write(f"{prefix} #{r_['ticket']}: {r_['message']}")
        st.rerun()
    if tripped:
        if st.button(
            "🔓 Clear Override (resume trading)", use_container_width=True,
            help="Removes the persistent state file and clears the in-process "
                 "sentinel. New orders will be accepted again (subject to "
                 "other risk gates).",
        ):
            clear_persistent_override()
            clear_runtime_override()
            st.success("Persistent override cleared. Trading resumed.")
            st.rerun()


def _render_compliance_block(symbol: str) -> tuple[str, bool]:
    import streamlit as st
    md(f"<div style='color:{C['cyan']};font-weight:700;margin-top:8px;margin-bottom:4px;'>🛡️ COMPLIANCE</div>")
    presets = _compliance_presets(symbol)
    compliance_preset = st.selectbox(
        "Preset",
        options=list(presets.keys()), index=0,
        help="Compliance gates run as a precondition inside execute_trade and "
             "SimulatedBroker. They check instrument whitelist/blacklist, "
             "trading hours, weekday, and max-trades-per-day. Pick a stricter "
             "preset to refuse fills outside policy.",
    )
    _compliance.DEFAULT_RULES = presets[compliance_preset](symbol)
    cstatus = _compliance.check_compliance(symbol)
    if cstatus.allow:
        md(f"<div style='color:{C['green']};font-size:0.72em;margin-top:4px;'>"
           f"✓ <b>{symbol}</b> allowed under this preset right now</div>")
    else:
        md(f"<div style='color:{C['red']};font-size:0.72em;margin-top:4px;'>"
           f"🚫 <b>{cstatus.rule}</b>: {cstatus.reason}</div>")
    return compliance_preset, cstatus.allow


def _render_footer(default_symbol: str) -> None:
    import streamlit as st
    st.divider()
    md(f"<div style='color:{C['gray']};font-size:0.7em;'>"
       f"🕒 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</div>")
    if st.button("🔄 Refresh Now", use_container_width=True):
        st.rerun()


def render_sidebar(default_symbol: Optional[str] = None) -> SidebarState:
    """Render the full sidebar; return a SidebarState snapshot.

    The caller is responsible for propagating the values into module
    globals and ``xtrade.config.DEFAULTS`` — see ``app.py`` for the wiring.
    """
    import streamlit as st
    default_symbol = default_symbol or DEFAULTS.symbol

    with st.sidebar:
        md(f"""<div style='background:linear-gradient(135deg,#0a1628,#0d2040);"""
           f"""border:1px solid {C["ice"]};border-radius:8px;padding:12px;"""
           f"""margin-bottom:16px;text-align:center;'>
              <div style='color:{C["ice"]};font-size:1.15em;font-weight:700;'>"""
           f"""⚡ GOLD AI PRO</div>
              <div style='color:{C["gold"]};font-size:0.7em;'>"""
           f"""v4.2 — Winter Edition · ICT · Institutional</div></div>""")

        (symbol, mode, lookback, k_floor, account_balance, risk_percent,
         gate_thr, adr_cv, cz_threshold, swing_order, vrvp_bins,
         auto_refresh) = _render_settings_block(default_symbol)

        st.divider()

        (max_daily_loss, max_consec_losses, max_concurrent_positions,
         manual_kill_switch) = _render_risk_limits_block(account_balance,
                                                          risk_percent)

        _render_emergency_halt_block(mode, symbol)

        compliance_preset, compliance_allow = _render_compliance_block(symbol)

        _render_footer(symbol)

    return SidebarState(
        symbol=symbol, prob_symbol=symbol, mode=mode,
        lookback=lookback, k_floor=k_floor,
        account_balance=account_balance, risk_percent=risk_percent,
        gate_thr=gate_thr, adr_cv=adr_cv, cz_threshold=cz_threshold,
        swing_order=swing_order, vrvp_bins=vrvp_bins, auto_refresh=auto_refresh,
        max_daily_loss=max_daily_loss, max_consec_losses=max_consec_losses,
        max_concurrent_positions=max_concurrent_positions,
        manual_kill_switch=manual_kill_switch,
        compliance_preset=compliance_preset, compliance_allow=compliance_allow,
    )


def sync_to_defaults(state: SidebarState) -> None:
    """Propagate sidebar state into ``xtrade.config.DEFAULTS`` so downstream
    ``check_kill_switch`` / ``check_exposure`` / ``check_drawdown_circuit``
    pick up the live settings."""
    # account_balance has capital-floor validation in __setattr__; we
    # allow undercapitalized when the user is in PAPER mode for
    # exploration, otherwise the validator raises a clean ValueError that
    # the dashboard can surface.
    if state.mode == "PAPER":
        DEFAULTS.allow_undercapitalized = True
    DEFAULTS.account_balance = state.account_balance
    DEFAULTS.risk_percent = state.risk_percent
    DEFAULTS.max_daily_loss = state.max_daily_loss
    DEFAULTS.max_consec_losses = state.max_consec_losses
    DEFAULTS.manual_kill_switch = state.manual_kill_switch
    DEFAULTS.max_concurrent_positions = state.max_concurrent_positions
