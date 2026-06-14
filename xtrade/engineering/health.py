"""Infrastructure health monitor.

Three checks that protect against the system itself going dark mid-trade.
The realized-PnL kill switch and the floating-DD circuit protect against
*bad trades*; this module protects against *bad infrastructure*.

Checks
------
1. **MT5 terminal alive** — ``ensure_mt5()`` reconnects if needed;
   ``terminal_info().connected`` confirms the broker socket; ``account_info()``
   returns the logged-in account or None.

2. **Daemon heartbeat** — :func:`write_heartbeat` is called by
   :mod:`xtrade.workflow.kill_switch_loop` every tick.
   :func:`check_daemon_heartbeat` fails if the file is missing OR its
   ``ts_unix`` is older than ``daemon_heartbeat_max_age_sec`` (default 120s
   — two daemon ticks plus grace).

3. **Clock drift** — compares ``time.time()`` against the latest
   ``mt5.symbol_info_tick().time`` (the broker server clock). Fails when
   the absolute difference exceeds ``clock_drift_max_sec`` (default 5s).
   On systems without MT5 the check is skipped (returns OK with
   ``checked=False``) — refusing to trade because we can't verify the
   clock would lock out the entire backtest / paper flow.

Integration
-----------
:func:`run_all_checks` is wired into :func:`xtrade.engineering.execution.execute_trade`
as a precondition, gated by ``Settings.require_health_checks`` (default
False so existing tests and backtests stay green). The dashboard turns
it on once the kill_switch_loop daemon is running.

The daemon itself runs the checks every tick and logs failures regardless.
A failed health check halts NEW orders but does NOT trip the persistent
kill-switch state — health failures are recoverable and trading should
resume automatically once the broker comes back.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Optional

from xtrade.config import DEFAULTS
from xtrade.engineering.secure_io import secure_write_json


# ─── Result types ────────────────────────────────────────────────────────────

@dataclass
class HealthCheck:
    name: str
    ok: bool
    reason: str
    details: dict = field(default_factory=dict)


@dataclass
class HealthStatus:
    ok: bool
    checks: list  # list[HealthCheck]
    ts: str

    @property
    def failed(self) -> list:
        return [c for c in self.checks if not c.ok]

    def summary(self) -> str:
        if self.ok:
            return f"OK ({len(self.checks)} checks)"
        names = ", ".join(c.name for c in self.failed)
        return f"FAIL ({len(self.failed)}/{len(self.checks)} failed: {names})"


# ─── Heartbeat — written by the daemon, read by everyone else ────────────────

def write_heartbeat(state: str = "ARMED", *,
                     heartbeat_file: Optional[str] = None,
                     extra: Optional[dict] = None) -> bool:
    """Write a fresh heartbeat record. Returns True on successful write.

    Section 3 (Security): the heartbeat file is read by execute_trade
    via :func:`check_daemon_heartbeat`. A tampered file with a freshly
    forged ``ts_unix`` could mask a dead daemon. ``secure_write_json``
    enforces 0o600 on POSIX.
    """
    path = heartbeat_file or DEFAULTS.daemon_heartbeat_file
    record = {
        "ts": datetime.now(UTC).isoformat(),
        "ts_unix": time.time(),
        "state": state,
        "pid": os.getpid(),
    }
    if extra:
        record.update(extra)
    return secure_write_json(path, record)


def read_heartbeat(heartbeat_file: Optional[str] = None) -> Optional[dict]:
    path = heartbeat_file or DEFAULTS.daemon_heartbeat_file
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


# ─── Individual checks ───────────────────────────────────────────────────────

def check_mt5_alive(_mt5=None) -> HealthCheck:
    """Confirm MT5 terminal is reachable, connected, and has a logged-in account.

    ``_mt5`` is a test seam — pass a mock module to avoid touching real MT5.
    """
    name = "mt5_alive"
    if _mt5 is None:
        try:
            import MetaTrader5 as mt5_mod
            _mt5 = mt5_mod
        except ImportError:
            return HealthCheck(name=name, ok=False,
                                reason="MetaTrader5 module not importable",
                                details={"hint": "install MetaTrader5"})

    try:
        from xtrade.engineering.mt5_client import ensure_mt5
        if not ensure_mt5():
            return HealthCheck(name=name, ok=False,
                                reason="ensure_mt5() returned False")
    except Exception as exc:
        return HealthCheck(name=name, ok=False,
                            reason=f"ensure_mt5 raised {exc!r}")

    try:
        info = _mt5.terminal_info()
        if info is None:
            return HealthCheck(name=name, ok=False,
                                reason="terminal_info() returned None")
        connected = getattr(info, "connected", True)
        if not connected:
            return HealthCheck(name=name, ok=False,
                                reason="terminal not connected to broker",
                                details={"trade_allowed": getattr(info, "trade_allowed", None)})

        acct = _mt5.account_info()
        if acct is None:
            return HealthCheck(name=name, ok=False,
                                reason="account_info() returned None (no login)")
        return HealthCheck(
            name=name, ok=True, reason="OK",
            details={
                "login": getattr(acct, "login", None),
                "balance": getattr(acct, "balance", None),
                "trade_allowed": getattr(info, "trade_allowed", None),
            },
        )
    except Exception as exc:
        return HealthCheck(name=name, ok=False,
                            reason=f"MT5 query raised {exc!r}")


def check_daemon_heartbeat(*, heartbeat_file: Optional[str] = None,
                            max_age_sec: Optional[float] = None,
                            _now_unix: Optional[float] = None,
                            ) -> HealthCheck:
    """Fail if heartbeat file is missing or stale (>max_age_sec old)."""
    name = "daemon_heartbeat"
    max_age = max_age_sec if max_age_sec is not None else DEFAULTS.daemon_heartbeat_max_age_sec
    now_u = _now_unix if _now_unix is not None else time.time()

    record = read_heartbeat(heartbeat_file)
    if record is None:
        return HealthCheck(name=name, ok=False,
                            reason="no heartbeat file (daemon never ran?)",
                            details={"max_age_sec": max_age})

    hb_unix = record.get("ts_unix")
    if hb_unix is None:
        return HealthCheck(name=name, ok=False,
                            reason="heartbeat file missing ts_unix field",
                            details={"record": record})

    age = now_u - float(hb_unix)
    if age > max_age:
        return HealthCheck(
            name=name, ok=False,
            reason=f"heartbeat stale: {age:.1f}s > {max_age:.1f}s",
            details={"age_sec": age, "max_age_sec": max_age,
                     "last_state": record.get("state"),
                     "last_ts": record.get("ts")},
        )

    return HealthCheck(name=name, ok=True, reason="OK",
                        details={"age_sec": round(age, 1),
                                 "last_state": record.get("state")})


def check_clock_drift(*, max_drift_sec: Optional[float] = None,
                       symbol: Optional[str] = None,
                       _now_local: Optional[float] = None,
                       _mt5=None) -> HealthCheck:
    """Compare local UTC against MT5 server tick time. ``_mt5`` is a test seam."""
    name = "clock_drift"
    max_drift = max_drift_sec if max_drift_sec is not None else DEFAULTS.clock_drift_max_sec
    local_u = _now_local if _now_local is not None else time.time()
    sym = symbol or DEFAULTS.symbol

    if _mt5 is None:
        try:
            import MetaTrader5 as mt5_mod
            _mt5 = mt5_mod
        except ImportError:
            return HealthCheck(name=name, ok=True,
                                reason="MT5 unavailable — skipped",
                                details={"checked": False})

    try:
        tick = _mt5.symbol_info_tick(sym)
        if tick is None or not hasattr(tick, "time"):
            return HealthCheck(name=name, ok=True,
                                reason="no tick available — skipped",
                                details={"checked": False})
        server_u = float(tick.time)
        drift = abs(local_u - server_u)
        if drift > max_drift:
            return HealthCheck(
                name=name, ok=False,
                reason=f"clock drift {drift:.1f}s > {max_drift:.1f}s",
                details={"drift_sec": drift,
                         "local_unix": local_u,
                         "server_unix": server_u},
            )
        return HealthCheck(name=name, ok=True, reason="OK",
                            details={"drift_sec": round(drift, 2)})
    except Exception as exc:
        # A clock check that itself throws shouldn't lock out trading.
        return HealthCheck(name=name, ok=True,
                            reason=f"clock check raised {exc!r} — skipped",
                            details={"checked": False})


# ─── Aggregator ──────────────────────────────────────────────────────────────

def run_all_checks(*,
                    skip_mt5: bool = False,
                    skip_heartbeat: bool = False,
                    skip_clock: bool = False,
                    heartbeat_file: Optional[str] = None,
                    ) -> HealthStatus:
    """Run every health check (unless explicitly skipped) and aggregate."""
    checks = []
    if not skip_mt5:
        checks.append(check_mt5_alive())
    if not skip_heartbeat:
        checks.append(check_daemon_heartbeat(heartbeat_file=heartbeat_file))
    if not skip_clock:
        checks.append(check_clock_drift())
    return HealthStatus(
        ok=all(c.ok for c in checks),
        checks=checks,
        ts=datetime.now(UTC).isoformat(),
    )
