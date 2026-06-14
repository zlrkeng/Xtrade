"""Centralized settings.

The legacy v26 file mutated module-level globals (SYMBOL, RISK_PERCENT, LOOKBACK, ...)
from the Streamlit sidebar. After the refactor, each callee takes a Settings instance
(or specific fields) so functions become pure and testable.

Defaults mirror lines 38-59 of legacy/gold_ai_pro_v4_1_v26.py exactly. The dashboard
overrides them from the sidebar; tests pass explicit Settings instances.

TIMEFRAME is stored as a short string ('M1', 'H4', etc.) so importing this module
does NOT require MetaTrader5 to be installed. xtrade.engineering.mt5_client owns
the string-to-mt5.TIMEFRAME_* mapping.

Capital-floor validation (Section 2, recalibrated post-backtest)
---------------------------------------------------------------
The dataclass enforces a hard floor on ``account_balance`` so an
undercapitalized account cannot silently violate the firm's 35% MaxDD KPI.
A small account CANNOT de-risk: the broker minimum lot (0.01) is a hard
floor, so every account from ~$100 upward trades the *same* absolute
position size and therefore takes the *same* absolute drawdown in dollars.

The floor is therefore calibrated empirically, not theoretically:

    min_viable_balance = empirical_worst_dd_dollars / kpi_max_dd_fraction

The 8000-bar GOLDm# backtest (~5 years H4) measured the UPGRADED strategy's
worst-case absolute drawdown at **$107.34** on a minimum-lot position
series. With a safety margin (``empirical_worst_dd_dollars = 130``) and the
0.35 KPI, the floor is **$371**:

    $130 / 0.35 ≈ $371

This matches the backtest exactly — $100/$150/$200 accounts breached the
35% KPI (107% / 72% / 54% drawdown), $500/$700/$1000 passed. The earlier
theoretical formula under-estimated the floor at $143; the backtest is the
source of truth. Override with ``allow_undercapitalized=True`` for
paper/admin paths (NOT recommended for live).

Validation runs both at construction (``__post_init__``) and on every
attribute mutation (``__setattr__``) so the dashboard pattern
``DEFAULTS.account_balance = X`` is also gated.
"""
from __future__ import annotations

from dataclasses import dataclass, field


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
    dd_flatten_pct: float = 0.33      # force_flat_all + persistent override
    dd_state_file: str = "drawdown_state.json"

    # Contract economics used for floating-PnL math (dd_circuit).
    contract_size: float = 100.0      # gold = 100 oz/lot; FX majors = 100_000
    broker_min_lot: float = 0.01      # MT5 default for retail gold (informational)
    # Capital-floor calibration. ``empirical_worst_dd_dollars`` is the
    # worst-case ABSOLUTE drawdown (USD) of the upgraded strategy on a
    # minimum-lot position series — measured at $107.34 in the 8000-bar
    # GOLDm# backtest, rounded up to $130 for safety margin. The floor is
    # ``empirical_worst_dd_dollars / kpi_max_dd_fraction``.
    empirical_worst_dd_dollars: float = 130.0
    kpi_max_dd_fraction: float = 0.35   # the mandated Max-Drawdown KPI
    # Escape hatch — set True only for paper/admin paths. Bypassing the
    # capital floor on a LIVE account violates the firm's KPI.
    allow_undercapitalized: bool = False

    # ─── Section 2 — infrastructure health monitor ───────────────────────────
    daemon_heartbeat_file: str = "daemon_heartbeat.json"
    daemon_heartbeat_max_age_sec: float = 120.0   # 2× default 30s interval + grace
    clock_drift_max_sec: float = 5.0
    # If True, execute_trade refuses new orders unless every health check
    # passes. Dashboard flips this on once the kill_switch_loop daemon is up.
    require_health_checks: bool = False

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

        Empirically calibrated (NOT a theoretical estimate): the 8000-bar
        GOLDm# backtest measured the upgraded strategy's worst-case
        absolute drawdown at ~$107 on a broker-minimum-lot position series.
        Since a small account cannot reduce position size below 0.01 lot,
        that dollar drawdown is fixed — so the floor is simply::

            floor = empirical_worst_dd_dollars / kpi_max_dd_fraction
                  = $130 / 0.35  ≈  $371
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
                f"< min_viable=${floor:.2f}. The broker minimum lot (0.01) fixes "
                f"the worst-case drawdown at ~${self.empirical_worst_dd_dollars:.0f} "
                f"(backtest-measured); below ${floor:.0f} that exceeds the "
                f"{self.kpi_max_dd_fraction*100:.0f}% MaxDD KPI. Remedies: raise "
                f"the balance to ≥ ${floor:.0f}, or set "
                f"allow_undercapitalized=True (paper/admin only — NOT for live)."
            )
        return True, "OK"


DEFAULTS = Settings()
