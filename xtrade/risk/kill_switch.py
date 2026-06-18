"""Risk team — Stage 7 gap fill.

The kill switch is the firm's last-line halt on new orders. It trips on any
of three conditions:

  1. Daily realized loss exceeds `max_daily_loss` (USD floor on today's PnL).
     Today = broker-local 00:00 to now; the function uses UTC date matching
     against `ts_close` ISO timestamps in the trade log.

  2. Last `max_consec_losses` closed trades were ALL losses. Default 4.

  3. Manual override flag (`manual_kill_switch=True` in Settings, or the
     `manual_override` kwarg).

The check is stateless — pass in the trade log path. Reads `winter_trade_log.json`
each call. For a high-frequency setup, wrap it in a TTL cache; for the
once-per-bar dashboard refresh this is fine as-is.

Wired as a precondition into `xtrade.engineering.execution.execute_trade`.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Optional

from xtrade.config import DEFAULTS
from xtrade.engineering.persistence import load_log
from xtrade.engineering.secure_io import secure_write_json


def _resolve_max_daily_loss(settings_max_daily_loss: Optional[float],
                             account_balance: float, risk_percent: float) -> float:
    """If max_daily_loss is None, default to 3x the per-trade risk budget."""
    if settings_max_daily_loss is not None:
        return float(settings_max_daily_loss)
    return account_balance * risk_percent * 3.0 / 100.0


def check_kill_switch(*,
                       trade_log_file: Optional[str] = None,
                       max_daily_loss: Optional[float] = None,
                       max_consec_losses: Optional[int] = None,
                       manual_override: Optional[bool] = None,
                       account_balance: Optional[float] = None,
                       risk_percent: Optional[float] = None,
                       _now_utc: Optional[datetime] = None,
                       ) -> tuple[bool, str]:
    """Return (allow, reason).

    `allow=False` means new orders should be rejected. Reason is a short
    human-readable string suitable for the dashboard banner.

    `_now_utc` is a test seam — defaults to `datetime.now(UTC)`.
    """
    if manual_override is None:
        manual_override = DEFAULTS.manual_kill_switch
    if manual_override:
        return False, "Manual kill switch active"

    # Persistent override (set by force_flat_all or set_persistent_override)
    tripped, state = is_persistent_override_active()
    if tripped:
        reason = (state or {}).get("reason", "Persistent kill switch active")
        return False, reason

    trade_log_file = trade_log_file or DEFAULTS.trade_log_file
    max_consec_losses = max_consec_losses if max_consec_losses is not None else DEFAULTS.max_consec_losses
    account_balance = account_balance if account_balance is not None else DEFAULTS.account_balance
    risk_percent = risk_percent if risk_percent is not None else DEFAULTS.risk_percent
    max_daily_loss_val = _resolve_max_daily_loss(
        max_daily_loss if max_daily_loss is not None else DEFAULTS.max_daily_loss,
        account_balance, risk_percent,
    )
    now = _now_utc or datetime.now(UTC)
    today = now.date().isoformat()

    logs = load_log(trade_log_file)
    closed = [t for t in logs if "profit" in t]

    # Today's realized PnL
    today_pnl = 0.0
    for t in closed:
        ts_close = t.get("ts_close") or t.get("ts") or ""
        if ts_close.startswith(today):
            today_pnl += float(t.get("profit", 0))

    if today_pnl <= -max_daily_loss_val:
        return False, f"Daily loss limit hit: ${today_pnl:.2f} <= -${max_daily_loss_val:.2f}"

    # Consecutive losses among the most recent N closed trades
    if max_consec_losses > 0 and len(closed) >= max_consec_losses:
        recent = closed[-max_consec_losses:]
        if all(float(t.get("profit", 0)) < 0 for t in recent):
            return False, f"Consecutive loss count hit: {max_consec_losses} losses in a row"

    return True, "OK"


_RUNTIME_OVERRIDE = False


def force_flat() -> bool:
    """Set the in-process halt sentinel. Use `force_flat_all()` to also close
    every open position. Use `set_persistent_override()` to survive restarts.
    """
    global _RUNTIME_OVERRIDE
    _RUNTIME_OVERRIDE = True
    return True


def runtime_override_active() -> bool:
    """True if EITHER the in-process sentinel OR the persistent state file is tripped.

    This is what `engineering.execution.execute_trade` and the
    `SimulatedBroker` check before placing any order, so persistence
    survives Streamlit restarts.
    """
    if _RUNTIME_OVERRIDE:
        return True
    tripped, _ = is_persistent_override_active()
    return tripped


def clear_runtime_override() -> None:
    """Clear the in-process sentinel. Does NOT touch the persistent file —
    call `clear_persistent_override()` for that.
    """
    global _RUNTIME_OVERRIDE
    _RUNTIME_OVERRIDE = False


# ─── Persistent override (survives Streamlit restarts) ───────────────────────

def is_persistent_override_active(state_file: Optional[str] = None) -> tuple[bool, Optional[dict]]:
    """Return (tripped, state_dict_or_None).

    state_dict has at least {tripped, ts_tripped, reason}; may also carry
    positions_closed, mode, and close_results from force_flat_all().
    """
    state_file = state_file or DEFAULTS.kill_switch_state_file
    if not os.path.exists(state_file):
        return False, None
    try:
        with open(state_file) as f:
            state = json.load(f)
        return bool(state.get("tripped", False)), state
    except Exception:
        return False, None


def set_persistent_override(reason: str, *,
                              state_file: Optional[str] = None,
                              extra: Optional[dict] = None) -> dict:
    """Write the kill-switch state file. Returns the state dict written.

    Section 3 (Security): the state file gates every new order via
    ``runtime_override_active()``; tampering with it would silently
    re-enable trading after a kill-switch trip. ``secure_write_json``
    enforces 0o600 permissions on POSIX so only the owning process /
    user can modify it.
    """
    state_file = state_file or DEFAULTS.kill_switch_state_file
    state = {
        "tripped": True,
        "ts_tripped": datetime.now(UTC).isoformat(),
        "reason": reason,
    }
    if extra:
        state.update(extra)
    secure_write_json(state_file, state)
    return state


def clear_persistent_override(state_file: Optional[str] = None) -> bool:
    """Delete the kill-switch state file. Returns True if anything was removed."""
    state_file = state_file or DEFAULTS.kill_switch_state_file
    if os.path.exists(state_file):
        try:
            os.remove(state_file)
            return True
        except Exception:
            return False
    return False


# ─── Force-flat: close every open position ───────────────────────────────────

def force_flat_all(*, mode: str = "LIVE",
                    symbol: Optional[str] = None,
                    paper_broker=None,
                    reason: str = "Manual force-flat",
                    persist: bool = True,
                    state_file: Optional[str] = None) -> dict:
    """Close every open position and set the persistent override (if persist=True).

    Returns a dict:
        {
          "mode": "LIVE" | "PAPER",
          "closed": [{ticket, message, ok}],
          "state": <state_dict>,
          "summary": "Closed N of M positions",
        }

    For LIVE mode, calls engineering.execution.close_pos / get_positions.
    For PAPER mode, uses paper_broker (creates SimulatedBroker if None) and
    closes at the latest M1 close price from MT5.
    """
    symbol = symbol or DEFAULTS.symbol
    results: list[dict] = []
    mode = mode.upper()

    if mode == "LIVE":
        # Lazy import to avoid circular deps
        from xtrade.engineering.execution import close_pos, get_positions

        positions = get_positions(symbol=symbol)
        for p in positions:
            ticket = getattr(p, "ticket", None)
            if ticket is None:
                continue
            res, msg = close_pos(ticket, symbol=symbol)
            results.append({"ticket": int(ticket), "ok": res is not None, "message": str(msg)})
    else:  # PAPER
        # Lazy imports
        try:
            from xtrade.data import TF_MAP, get_ohlcv          # dashboard: data layer
        except ImportError:                                    # engine: no xtrade.data pkg
            from xtrade.engineering.mt5_client import TF_MAP, get_ohlcv
        from xtrade.workflow.paper_trading import SimulatedBroker

        if paper_broker is None:
            paper_broker = SimulatedBroker()
        open_positions = paper_broker.list_open()

        close_price = 0.0
        if open_positions:
            df = get_ohlcv(symbol, TF_MAP.get("M1"), 5)
            if df is not None and len(df) > 0:
                close_price = round(float(df["close"].iloc[-1]), 2)

        for p in open_positions:
            ticket = int(p.get("ticket", 0))
            entry_fallback = float(p.get("entry", close_price or 0.0))
            cp = close_price if close_price > 0 else entry_fallback
            closed, msg = paper_broker.close(ticket, close_price=cp)
            results.append({"ticket": ticket, "ok": closed is not None, "message": str(msg)})

    ok_count = sum(1 for r in results if r["ok"])
    summary = f"Closed {ok_count} of {len(results)} positions ({mode})"

    state = None
    if persist:
        state = set_persistent_override(
            reason,
            state_file=state_file,
            extra={
                "mode": mode,
                "symbol": symbol,
                "positions_closed": [r["ticket"] for r in results if r["ok"]],
                "close_results": results,
                "summary": summary,
            },
        )
    # Also set the in-process flag for immediate effect
    force_flat()

    return {"mode": mode, "closed": results, "state": state, "summary": summary}


# ─── Consolidated verdict (P1.4) ─────────────────────────────────────────────

@dataclass(frozen=True)
class KillSwitchVerdict:
    """The firm's single consolidated kill-switch verdict (realized + unrealized)."""
    allow: bool          # False -> reject new entries
    tier: str            # OVERRIDE | REALIZED | DD_FLATTEN | DD_HALT | DD_WARN | OK
    reason: str
    flatten: bool        # True -> the autonomous force-flat tier fired (close all)


def assess_kill_switch(*, mode: str = "LIVE", symbol: Optional[str] = None,
                        trade_log_file: Optional[str] = None,
                        broker=None, current_price: Optional[float] = None,
                        account_balance: Optional[float] = None,
                        update_state: bool = True) -> KillSwitchVerdict:
    """The ONE kill-switch verdict every ``execute_trade`` runs as its hard
    precondition. Evaluates the tiers in priority order, returning the first
    blocking one (or OK):

      0. OVERRIDE   — manual / persistent force-flat sentinel set.
      1. REALIZED   — daily realized-loss cap OR consecutive-loss halt
                      (``check_kill_switch``: the closed-trade tiers).
      2. UNREALIZED — floating-equity drawdown vs the peak high-water mark
                      (``check_drawdown_circuit``): DD_WARN (allow) /
                      DD_HALT (block) / DD_FLATTEN (block + ``flatten=True``).

    The DD_FLATTEN threshold is the **35% MaxDD KPI minus a safety margin**
    (``Settings.dd_flatten_pct = kpi_max_dd_fraction - dd_safety_margin``), so the
    autonomous halt always fires strictly before the firm's KPI is breached.
    Callers reject new entries when ``allow`` is False; when ``flatten`` is True
    they also ``force_flat_all`` (the daemon's ``auto_flatten_if_breached`` does
    this autonomously).
    """
    # Tier 0 — force-flat override (in-process sentinel or persistent state file).
    if runtime_override_active():
        return KillSwitchVerdict(allow=False, tier="OVERRIDE", flatten=False,
                                 reason="force-flat override active (manual / persistent)")

    # Tiers 1-2 — realized PnL (daily-loss cap, consecutive-loss halt).
    ok, reason = check_kill_switch(trade_log_file=trade_log_file,
                                    account_balance=account_balance)
    if not ok:
        return KillSwitchVerdict(allow=False, tier="REALIZED", reason=reason, flatten=False)

    # Tier 3 — unrealized floating drawdown vs peak. Lazy import: dd_circuit
    # imports kill_switch.force_flat_all lazily, so a top-level import here would
    # risk a cycle.
    from xtrade.risk.dd_circuit import (
        check_drawdown_circuit, DD_FLATTEN, DD_HALT, DD_WARN,
    )
    dd = check_drawdown_circuit(mode=mode, symbol=symbol, broker=broker,
                                 current_price=current_price,
                                 account_balance=account_balance,
                                 update_state=update_state)
    if dd.status == DD_FLATTEN:
        return KillSwitchVerdict(allow=False, tier="DD_FLATTEN", reason=dd.reason, flatten=True)
    if dd.status == DD_HALT:
        return KillSwitchVerdict(allow=False, tier="DD_HALT", reason=dd.reason, flatten=False)
    if dd.status == DD_WARN:
        return KillSwitchVerdict(allow=True, tier="DD_WARN", reason=dd.reason, flatten=False)
    return KillSwitchVerdict(allow=True, tier="OK", reason=dd.reason, flatten=False)
