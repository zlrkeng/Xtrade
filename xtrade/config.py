"""Centralized settings.

The legacy v26 file mutated module-level globals (SYMBOL, RISK_PERCENT, LOOKBACK, ...)
from the Streamlit sidebar. After the refactor, each callee takes a Settings instance
(or specific fields) so functions become pure and testable.

Defaults mirror lines 38-59 of legacy/gold_ai_pro_v4_1_v26.py exactly. The dashboard
overrides them from the sidebar; tests pass explicit Settings instances.

TIMEFRAME is stored as a short string ('M1', 'H4', etc.) so importing this module
does NOT require MetaTrader5 to be installed. xtrade.engineering.mt5_client owns
the string-to-mt5.TIMEFRAME_* mapping.

Capital-floor validation (Section 2, recalibrated for the broker-verified spec)
-------------------------------------------------------------------------------
The dataclass enforces a hard floor on ``account_balance`` so an
undercapitalized account cannot silently violate the firm's 35% MaxDD KPI.
A small account CANNOT de-risk below the broker minimum lot (GOLDm#
``volume_min`` = 0.1): once the risk-% budget wants less than 0.1 lot the
account trades the *same* absolute position size and takes the *same*
absolute drawdown in dollars.

The floor is calibrated empirically, not theoretically:

    min_viable_balance = empirical_worst_dd_dollars / kpi_max_dd_fraction

The 5-year GOLDm# backtest (~7,850 H4 bars) measured the UPGRADED strategy's
worst-case absolute drawdown at **$10.73** on a minimum-lot (0.1) position
series under the broker-verified contract spec (1 lot = 1 oz). With a safety
margin (``empirical_worst_dd_dollars = 15``) and the 0.35 KPI, the floor is
**~$43**:

    $15 / 0.35 ≈ $43

Every modeled tier $100–$1000 now holds the 35% KPI (10.7% / 7.2% / 5.4% /
2.1% / 1.5% / 1.1% drawdown), so $100–$300 accounts are viable. This
supersedes the earlier 100/0.01 convention, which modeled a 1-oz minimum
(10x the real 0.1-oz floor) and so reported a $107.34 worst-case DD and a
$371 floor — both 10x too pessimistic. Override with
``allow_undercapitalized=True`` for paper/admin paths.

Validation runs both at construction (``__post_init__``) and on every
attribute mutation (``__setattr__``) so the dashboard pattern
``DEFAULTS.account_balance = X`` is also gated.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from xtrade import symbols


# Field names whose mutation must re-run the capital-floor validator.
_CAPITAL_FLOOR_KEYS = frozenset({
    "account_balance",
    "empirical_worst_dd_dollars",
    "kpi_max_dd_fraction",
    "allow_undercapitalized",
})


class CapitalFloorError(ValueError):
    """Raised when account_balance is below the structurally-viable floor."""


@dataclass
class Settings:
    symbol: str = "GOLDm#"
    prob_symbol: str = "XAUUSD"

    timeframe: str = "H4"
    bars: int = 2000

    adr_base: int = 5
    atr_period: int = 14
    lookback: int = 250
    adr_cv: float = 1.0
    k_floor: float = 1.00

    account_balance: float = 10_000.0
    risk_percent: float = 1.0

    gate_thr: int = 50
    anti_chase_pct: float = 0.2
    cz_threshold: float = 6.0
    swing_order: int = 20

    volume_spike_mult: float = 1.5
    obv_trend_period: int = 20
    mfi_overbought: int = 80
    mfi_oversold: int = 20

    trade_log_file: str = "winter_trade_log.json"
    volume_monitor_log_file: str = "volume_monitor_log.json"
    paper_trade_log_file: str = "paper_trade_log.json"
    # Persistent kill-switch state. Set when force_flat fires (manually or
    # auto-tripped) so a Streamlit restart doesn't clear the lockout.
    kill_switch_state_file: str = "kill_switch_state.json"

    # Stage 7 — risk limits (kill switch + exposure cap).
    # max_daily_loss: USD floor for today's realized PnL. Default 3x daily risk budget
    # (= 3 * risk_percent * account_balance / 100). None means "compute from balance & risk%".
    max_daily_loss: float | None = None
    max_consec_losses: int = 4
    manual_kill_switch: bool = False
    max_concurrent_positions: int = 3
    # Gross notional ceiling as a multiple of account_balance (10 = 10x leverage cap).
    max_gross_notional_mult: float = 10.0

    # ─── Section 2 — unrealized drawdown circuit breaker ─────────────────────
    # All three thresholds are fractions of peak equity. They sit BELOW the
    # firm's 35% MaxDD KPI so the circuit fires before the KPI is breached.
    dd_warn_pct: float = 0.20         # log + dashboard banner only
    max_dd_pct: float = 0.30          # halt new entries
    # The autonomous force-flat threshold is NOT a magic number: __post_init__
    # derives it as ``kpi_max_dd_fraction - dd_safety_margin`` (0.35 - 0.02 =
    # 0.33), so the flatten ALWAYS sits a fixed margin BELOW the firm's 35%
    # MaxDD KPI by construction. Pass dd_flatten_pct explicitly only in tests.
    dd_flatten_pct: float | None = None   # derived from the KPI (see __post_init__)
    dd_safety_margin: float = 0.02        # flatten = kpi_max_dd_fraction - this
    dd_state_file: str = "drawdown_state.json"

    # Contract economics for floating-PnL math (dd_circuit) and sizing.
    # SINGLE SOURCE OF TRUTH: these are NOT hardcoded — they are resolved from
    # the per-symbol registry (xtrade.symbols) in __post_init__ off ``symbol``
    # unless explicitly overridden at construction. For GOLDm# this yields the
    # broker-verified 1.0 oz/lot contract and 0.1 volume_min; the old hardcoded
    # 100 / 0.01 convention modeled a 1-oz floor (10x the real 0.1-oz minimum)
    # and overstated small-account drawdown ~10x — the bug this registry kills.
    contract_size: float | None = None   # resolved from symbols.contract_size(symbol)
    broker_min_lot: float | None = None  # resolved from symbols.min_lot(symbol)
    # Capital-floor calibration. ``empirical_worst_dd_dollars`` is the
    # worst-case ABSOLUTE drawdown (USD) of the upgraded strategy on a
    # minimum-lot (0.1) position series — measured at $10.73 in the 5-year
    # GOLDm# backtest under the broker-verified 1.0/0.1 spec, rounded up to
    # $15 for safety margin. The floor is
    # ``empirical_worst_dd_dollars / kpi_max_dd_fraction`` ≈ $43.
    empirical_worst_dd_dollars: float = 15.0
    kpi_max_dd_fraction: float = 0.35   # the mandated Max-Drawdown KPI
    # Escape hatch — set True only for paper/admin paths. Bypassing the
    # capital floor on a LIVE account violates the firm's KPI.
    allow_undercapitalized: bool = False

    # ─── P1 — Trade management (xtrade.risk.trade_manager) ───────────────────
    # Textbook exit discipline enforced identically across paper / replay /
    # backtest (and, in P1.5, live) by the pure TradeManager decision module.
    tp1_r: float = 1.0                     # TP1 at 1:1 R; caller resolves min(R, nearest pivot)
    tp1_close_fraction: float = 0.5        # fraction closed at TP1 (banks profit -> risk-free runner)
    move_to_be: bool = True                # move SL to break-even once TP1 fills
    be_offset: float = 0.0                 # BE price = entry +/- be_offset (price units; cover spread)
    trail_enabled: bool = True             # trail SL behind protected swings after BE
    trail_atr_mult: float = 0.5            # ATR buffer left beyond the wick when trailing
    pyramid_add_risk_factor: float = 0.5   # 2nd/3rd adds (<= max_concurrent_positions) sized at this x base

    # ─── Section 2 — infrastructure health monitor ───────────────────────────
    daemon_heartbeat_file: str = "daemon_heartbeat.json"
    daemon_heartbeat_max_age_sec: float = 120.0   # 2× default 30s interval + grace
    clock_drift_max_sec: float = 5.0
    # If True, execute_trade refuses new orders unless every health check
    # passes. Dashboard flips this on once the kill_switch_loop daemon is up.
    require_health_checks: bool = False
    # P1.5 — opt-in LIVE trade-management loop (manage_open_positions). When
    # False the daemon NEVER modifies a live stop or scales out a live
    # position; paper management always runs. A hard safety gate on live orders.
    enable_live_management: bool = False
    # P2.2 — SMC confluence de-rate overlay (smc_live_derate). When True, phase3
    # runs the 5-rule SMC confluence + cascade on an already-allowed, already-sized
    # trade and may only LOWER the lot (never raise it above the news/session caps).
    # ENABLED 2026-06-21 after the OOS + Monte-Carlo gate (H4 5y + H1 4-fold incl.
    # the min_conf=55 marginal-setup stress): the tuned selective trap-veto
    # maintained or improved Max DD and PF across every fold, with no return cost.
    enable_smc_confluence: bool = True
    # P3.6 — structural SL overlay (risk.stops.calc_structural_stop). When True, the
    # LIVE decision (analysis.analyze) places the stop just beyond the protective
    # OB/FVG instead of a wide ATR stop, so risk-based sizing reflects the tighter,
    # VALID stop. STRICT guardrails (enforced in analyze): H4 timeframe ONLY, and
    # only when signal confidence >= 65 — below that it falls back to the ATR
    # baseline (we do not trade drawdown for return on marginal setups). The
    # 0.5xATR noise floor + the SMC trap-veto protect the tighter stop. Default
    # False. DEMOTED 2026-06-22: the original +26% validation was NOT reproducible
    # (committed harness tools/run_structural_ab.py: overlay non-additive / mildly
    # harmful across conf 55-65, SMC on/off; near-inert on the live full-7 stack).
    # Do NOT re-arm without a faithful, reproducible OOS validation in that harness.
    enable_structural_sl: bool = False

    # ─── Section 4 — JSON log rotation (xtrade.engineering.log_rotation) ─────
    # The trade log + volume monitor log are append-only JSON arrays. Without
    # rotation they grow unbounded in a long-running deployment. The
    # ``JSONLogRotator`` rolls them over by record count OR raw-bytes cap.
    log_max_records: int = 5000              # active-file record ceiling
    log_max_bytes: int = 5 * 1024 * 1024     # 5 MB raw-bytes ceiling
    log_backup_count: int = 3                # <base>.1.json .. <base>.3.json
    log_keep_after_rotate: int = 0           # records carried into the new active file

    # ─── Capital-floor validation ────────────────────────────────────────────

    def __post_init__(self):
        # Resolve per-symbol contract economics from the single-source-of-truth
        # registry (xtrade.symbols) unless explicitly overridden at construction.
        # This eliminates the hardcoded contract/min-lot globals: the values now
        # flow from one place, so the engine and dashboard can never re-diverge
        # on instrument metadata (the GOLDm# 10x-bug class).
        if self.contract_size is None:
            self.contract_size = symbols.contract_size(self.symbol)
        if self.broker_min_lot is None:
            self.broker_min_lot = symbols.min_lot(self.symbol)
        # Anchor the autonomous force-flat threshold to the MaxDD KPI: it sits a
        # fixed safety margin below the KPI by construction (0.35 - 0.02 = 0.33),
        # so the circuit force-flattens BEFORE the firm's KPI is ever breached.
        if self.dd_flatten_pct is None:
            self.dd_flatten_pct = round(self.kpi_max_dd_fraction - self.dd_safety_margin, 4)
        ok, reason = self.validate_capital_floor()
        if not ok:
            raise CapitalFloorError(reason)

    def __setattr__(self, name, value):
        # Use object.__setattr__ to avoid recursing through this hook.
        object.__setattr__(self, name, value)
        if name in _CAPITAL_FLOOR_KEYS and self._fully_initialized():
            ok, reason = self.validate_capital_floor()
            if not ok:
                # Roll back the offending assignment so the object stays
                # internally consistent. Without this, an exception during
                # __setattr__ leaves the field set to the bad value.
                # We re-read the previous good value from validate's payload?
                # Simpler: just raise. The caller is responsible for catching
                # and re-setting. Document this in the error message.
                raise CapitalFloorError(reason)

    def _fully_initialized(self) -> bool:
        # NOTE: ``hasattr`` is wrong here — dataclass fields are class
        # attributes with defaults, so hasattr returns True for every field
        # even before __init__ assigns the instance attribute. We check
        # ``__dict__`` instead so we only validate once every capital-floor
        # field has been bound on THIS instance.
        d = self.__dict__
        return all(k in d for k in _CAPITAL_FLOOR_KEYS)

    # ─── Capital-floor public API ────────────────────────────────────────────

    def min_viable_balance(self) -> float:
        """Smallest balance whose worst-case drawdown stays within the KPI.

        Empirically calibrated (NOT a theoretical estimate): the 5-year
        GOLDm# backtest measured the upgraded strategy's worst-case
        absolute drawdown at ~$10.73 on a broker-minimum-lot (0.1) position
        series. Since a small account cannot reduce position size below the
        0.1 broker minimum, that dollar drawdown is fixed — so the floor is::

            floor = empirical_worst_dd_dollars / kpi_max_dd_fraction
                  = $15 / 0.35  ≈  $43
        """
        if self.kpi_max_dd_fraction <= 0:
            return float("inf")
        return self.empirical_worst_dd_dollars / self.kpi_max_dd_fraction

    def validate_capital_floor(self) -> tuple[bool, str]:
        """Check that ``account_balance ≥ min_viable_balance()``.

        Returns (ok, reason). ``allow_undercapitalized=True`` short-circuits
        to OK with a soft-warning message for visibility.
        """
        floor = self.min_viable_balance()
        if self.allow_undercapitalized:
            if self.account_balance < floor:
                return True, (
                    f"OK (override): account_balance=${self.account_balance:.2f} "
                    f"< min_viable=${floor:.2f}; allow_undercapitalized=True"
                )
            return True, "OK"
        if self.account_balance < floor:
            return False, (
                f"Capital floor breached: account_balance=${self.account_balance:.2f} "
                f"< min_viable=${floor:.2f}. The broker minimum lot (0.1) fixes "
                f"the worst-case drawdown at ~${self.empirical_worst_dd_dollars:.0f} "
                f"(backtest-measured); below ${floor:.0f} that exceeds the "
                f"{self.kpi_max_dd_fraction*100:.0f}% MaxDD KPI. Remedies: raise "
                f"the balance to ≥ ${floor:.0f}, or set "
                f"allow_undercapitalized=True (paper/admin only — NOT for live)."
            )
        return True, "OK"


DEFAULTS = Settings()
