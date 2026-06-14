"""Risk team — unrealized drawdown circuit breaker.

The realized-PnL kill switch (``xtrade.risk.kill_switch``) only sees CLOSED
trades. A single very large losing position can bleed past the daily cap
before any closed-trade gate fires, so we also need a check that monitors
the live FLOATING equity (account balance + sum of unrealized P&L on every
open position) against a peak-equity high-water mark.

Three threshold tiers (all configurable in :class:`xtrade.config.Settings`):

    dd_warn_pct     = 0.20   log + dashboard banner; entries allowed
    max_dd_pct      = 0.30   halt new entries; positions kept open
    dd_flatten_pct  = 0.33   force_flat_all + persistent override

All three sit BELOW the firm's strict 35% MaxDD KPI so the circuit fires
before the KPI is breached.

State persistence
-----------------
Peak equity is persisted to ``drawdown_state.json`` (path from Settings)
so a Streamlit restart doesn't reset the high-water mark. File permissions
are tightened to ``0o600`` on write (Section 3 will retrofit the same to
the existing state files).

The file structure::

    {
      "peak_equity": 1250.0,
      "peak_ts":     "2026-05-20T10:30:00Z",
      "initial_balance": 1000.0,
      "last_equity": 1180.0,
      "last_ts":     "2026-05-20T14:00:00Z"
    }
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Optional

from xtrade.config import DEFAULTS
from xtrade.engineering.secure_io import secure_write_json


# Status codes returned by :func:`check_drawdown_circuit`.
DD_OK = "OK"
DD_WARN = "WARN"
DD_HALT = "HALT"
DD_FLATTEN = "FLATTEN"


# ─── Persistent state ────────────────────────────────────────────────────────

@dataclass
class DDState:
    """Persisted high-water-mark state."""
    peak_equity: float
    peak_ts: str
    initial_balance: float
    last_equity: float = 0.0
    last_ts: str = ""

    @classmethod
    def initial(cls, balance: float) -> "DDState":
        ts = datetime.now(UTC).isoformat()
        return cls(
            peak_equity=float(balance), peak_ts=ts,
            initial_balance=float(balance),
            last_equity=float(balance), last_ts=ts,
        )


@dataclass
class DDVerdict:
    """Result of a circuit-breaker check."""
    status: str          # DD_OK | DD_WARN | DD_HALT | DD_FLATTEN
    allow: bool          # False if status in (HALT, FLATTEN)
    dd_pct: float        # current drawdown as a fraction (0..1)
    equity: float        # current floating equity
    peak: float          # peak equity (high-water mark, after this tick)
    floating_pnl: float  # sum of unrealized P&L on open positions
    realized_pnl: float  # equity - balance - floating  (≈ 0 in normal operation)
    reason: str          # human-readable, suitable for dashboard banner
    n_positions: int     # open position count at check time


def _state_path(state_file: Optional[str]) -> str:
    return state_file or DEFAULTS.dd_state_file


def load_dd_state(state_file: Optional[str] = None) -> Optional[DDState]:
    """Load persisted DD state. Returns None on missing / corrupt file."""
    path = _state_path(state_file)
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return DDState(**data)
    except Exception:
        return None


def save_dd_state(state: DDState, state_file: Optional[str] = None) -> None:
    """Write DD state to disk via secure_write_json (atomic + 0o600)."""
    path = _state_path(state_file)
    secure_write_json(path, asdict(state))


def reset_dd_state(state_file: Optional[str] = None) -> bool:
    """Delete the persisted state file. Returns True if a file was removed."""
    path = _state_path(state_file)
    if os.path.exists(path):
        try:
            os.remove(path)
            return True
        except Exception:
            return False
    return False


# ─── Floating-equity calculation ─────────────────────────────────────────────

def _live_floating_pnl(symbol: str) -> tuple[float, int]:
    """Sum of unrealized P&L over live MT5 positions for ``symbol``.

    MT5 reports ``Position.profit`` in account currency already, so we just
    sum it. Lazy-imports the broker so this module loads cleanly on
    machines without MetaTrader5.
    """
    try:
        from xtrade.engineering.execution import get_positions
        positions = get_positions(symbol=symbol)
    except Exception:
        return 0.0, 0
    pnl = sum(float(getattr(p, "profit", 0.0)) for p in positions)
    return pnl, len(positions)


def _paper_floating_pnl(broker, current_price: float,
                         contract_size: float) -> tuple[float, int]:
    """Sum of unrealized P&L over paper positions held by ``broker``.

    ``broker.list_open()`` returns dicts with ``entry``, ``lot``, ``signal``.
    P&L = direction · (price − entry) · lot · contract_size.
    """
    if broker is None:
        return 0.0, 0
    pnl = 0.0
    open_pos = broker.list_open()
    for p in open_pos:
        direction = 1.0 if p["signal"] == "BUY" else -1.0
        entry = float(p["entry"])
        lot = float(p["lot"])
        pnl += direction * (float(current_price) - entry) * lot * contract_size
    return pnl, len(open_pos)


def compute_floating_equity(*,
                            mode: str = "LIVE",
                            symbol: Optional[str] = None,
                            account_balance: Optional[float] = None,
                            broker=None,
                            current_price: Optional[float] = None,
                            contract_size: Optional[float] = None,
                            ) -> tuple[float, float, int]:
    """Return ``(equity, floating_pnl, n_positions)``.

    LIVE mode pulls positions from MT5 and uses broker-reported floating
    P&L. PAPER mode computes from the SimulatedBroker's open list and the
    supplied ``current_price`` (typically the M1 close).
    """
    symbol = symbol or DEFAULTS.symbol
    balance = account_balance if account_balance is not None else DEFAULTS.account_balance
    contract = contract_size if contract_size is not None else DEFAULTS.contract_size

    if mode.upper() == "PAPER":
        price = float(current_price) if current_price is not None else 0.0
        pnl, n = _paper_floating_pnl(broker, price, contract)
    else:
        pnl, n = _live_floating_pnl(symbol)

    return balance + pnl, pnl, n


# ─── Circuit-breaker check ───────────────────────────────────────────────────

def check_drawdown_circuit(*,
                            mode: str = "LIVE",
                            symbol: Optional[str] = None,
                            account_balance: Optional[float] = None,
                            broker=None,
                            current_price: Optional[float] = None,
                            contract_size: Optional[float] = None,
                            state_file: Optional[str] = None,
                            warn_pct: Optional[float] = None,
                            halt_pct: Optional[float] = None,
                            flatten_pct: Optional[float] = None,
                            update_state: bool = True,
                            _now_utc: Optional[datetime] = None,
                            ) -> DDVerdict:
    """Compute floating-equity drawdown vs persisted peak; return verdict.

    Side effects (when ``update_state=True``): the on-disk peak is bumped
    if equity made a new high; ``last_equity`` / ``last_ts`` are refreshed.
    Pass ``update_state=False`` for read-only inspection (dashboard refresh).
    """
    balance = account_balance if account_balance is not None else DEFAULTS.account_balance
    warn_t = warn_pct if warn_pct is not None else DEFAULTS.dd_warn_pct
    halt_t = halt_pct if halt_pct is not None else DEFAULTS.max_dd_pct
    flat_t = flatten_pct if flatten_pct is not None else DEFAULTS.dd_flatten_pct
    now_iso = (_now_utc or datetime.now(UTC)).isoformat()

    equity, floating, n_pos = compute_floating_equity(
        mode=mode, symbol=symbol, account_balance=balance,
        broker=broker, current_price=current_price, contract_size=contract_size,
    )

    state = load_dd_state(state_file) or DDState.initial(balance)

    # Peak only grows. The high-water mark is the maximum of (persisted peak,
    # current equity, original balance) so a missing state file doesn't make
    # a fresh new high look like a recovery.
    peak = max(state.peak_equity, equity, balance)
    if equity > state.peak_equity:
        state.peak_equity = equity
        state.peak_ts = now_iso
    elif balance > state.peak_equity:
        # Defensive: persisted peak somehow fell below starting balance.
        state.peak_equity = balance
        state.peak_ts = now_iso
    state.last_equity = equity
    state.last_ts = now_iso

    peak = state.peak_equity
    dd = max(0.0, (peak - equity) / peak) if peak > 0 else 0.0

    if dd >= flat_t:
        status, allow = DD_FLATTEN, False
        reason = (f"DD CIRCUIT (flatten): drawdown {dd*100:.1f}% "
                  f"≥ flatten threshold {flat_t*100:.1f}% — "
                  f"peak ${peak:.2f}, equity ${equity:.2f}, "
                  f"floating ${floating:+.2f}, {n_pos} open")
    elif dd >= halt_t:
        status, allow = DD_HALT, False
        reason = (f"DD CIRCUIT (halt): drawdown {dd*100:.1f}% "
                  f"≥ halt threshold {halt_t*100:.1f}% — "
                  f"peak ${peak:.2f}, equity ${equity:.2f}, "
                  f"floating ${floating:+.2f}, {n_pos} open")
    elif dd >= warn_t:
        status, allow = DD_WARN, True
        reason = (f"DD CIRCUIT (warn): drawdown {dd*100:.1f}% "
                  f"≥ warn threshold {warn_t*100:.1f}% — entries still allowed "
                  f"(peak ${peak:.2f}, equity ${equity:.2f})")
    else:
        status, allow = DD_OK, True
        reason = (f"OK: drawdown {dd*100:.2f}% "
                  f"(peak ${peak:.2f}, equity ${equity:.2f}, "
                  f"floating ${floating:+.2f})")

    if update_state:
        save_dd_state(state, state_file)

    return DDVerdict(
        status=status, allow=allow, dd_pct=dd, equity=equity,
        peak=state.peak_equity, floating_pnl=floating,
        realized_pnl=equity - balance - floating,
        reason=reason, n_positions=n_pos,
    )


def auto_flatten_if_breached(*,
                              mode: str = "LIVE",
                              symbol: Optional[str] = None,
                              **circuit_kwargs) -> tuple[DDVerdict, Optional[dict]]:
    """Run :func:`check_drawdown_circuit`; if status is ``FLATTEN``,
    immediately call ``force_flat_all`` and return its result.

    Returns ``(verdict, flatten_result_or_None)``. Suitable for the daemon
    main loop and for the dashboard's "panic flatten" code path.
    """
    verdict = check_drawdown_circuit(mode=mode, symbol=symbol, **circuit_kwargs)
    flatten_result = None
    if verdict.status == DD_FLATTEN:
        # Lazy import to avoid a circular at module load.
        from xtrade.risk.kill_switch import force_flat_all
        flatten_result = force_flat_all(
            mode=mode, symbol=symbol,
            reason=f"DD CIRCUIT auto-flatten: {verdict.reason}",
        )
    return verdict, flatten_result
