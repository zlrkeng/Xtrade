"""Shared context passed to every dashboard panel (Phase 3, Thrust 2).

Panels render from two inputs: an :class:`xtrade.quant.analysis.Analysis`
(``a`` — the market edge) and a :class:`PanelContext` (``ctx`` — everything
else the legacy monolith read as module globals: sidebar config, account
reporting, and the dashboard's broker-action callbacks). This replaces the
transitional ``globals().update(vars(A))`` bridge with explicit, typed inputs.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable


@dataclass
class PanelContext:
    # ── Sidebar / config (mirror the dashboard's uppercase globals) ──────────
    SYMBOL: str
    PROB_SYMBOL: str
    MODE: str
    TIMEFRAME: Any
    BARS: int
    LOOKBACK: int
    ADR_BASE: int
    ATR_PERIOD: int
    ADR_CV: float
    K_FLOOR: float
    ANTI_CHASE_PCT: float
    GATE_THR: int
    SWING_ORDER: int
    CZ_THRESHOLD: float
    VRVP_BINS: int
    ACCOUNT_BALANCE: float
    RISK_PERCENT: float
    TRADE_LOG_FILE: str
    MAX_DAILY_LOSS: float
    MAX_CONSEC_LOSSES: int
    MAX_CONCURRENT_POSITIONS: int
    MANUAL_KILL_SWITCH: bool
    COMPLIANCE_PRESET: str
    auto_refresh: bool
    OBV_TREND_PERIOD: int
    VOLUME_SPIKE_MULT: float
    MFI_OVERBOUGHT: int
    MFI_OVERSOLD: int
    # ── Account reporting / derived display values ───────────────────────────
    trade_stats: dict
    hit_wins: int
    hit_total: int
    hit_rate: float
    risk_m: dict
    defs_str: str
    hint_color: str
    mt5_deals: Any
    positions: Any
    cached_vol_analysis: Any   # hoisted M15 volume analysis (shared zones↔execution)
    # ── Broker-action callbacks (the dashboard's adapters) ───────────────────
    execute_trade: Callable
    get_positions: Callable
    close_pos: Callable
    lot_size_calc: Callable
    analyze_volume_v2: Callable
    get_ohlcv: Callable
    get_tf_data: Callable
    save_trade_log: Callable
    get_mt5_deal_history: Callable
    get_daily_ohlcv: Callable
    get_weekly_ohlcv: Callable
    get_monthly_ohlcv: Callable
