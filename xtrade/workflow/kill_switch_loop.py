"""Background kill-switch daemon — Stage 7+ gap fill.

Polls ``check_kill_switch`` on an interval and force-flats every open position
if any limit breaches between dashboard refreshes. Designed to run as a separate
process alongside Streamlit (the dashboard's 30 s rerender is too slow to act
as a real kill switch).

Coordination with the dashboard is implicit via the persistent state file
(``kill_switch_state.json``):

  * When the daemon auto-trips, it calls ``force_flat_all()`` which writes
    the state file. On its next rerun the Streamlit dashboard reads the file
    and shows the red banner with the same details.

  * When the user clicks "Clear Override" in the dashboard, the state file
    is deleted. On its next tick the daemon sees no persistent override and
    re-evaluates conditions. If conditions ARE still tripped (e.g. today's
    PnL is still below the limit), the daemon WILL auto-trip again
    immediately — by design, the daemon enforces; the user can override,
    but underlying conditions must change for the override to stick.

Usage::

    python -m xtrade.workflow.kill_switch_loop                     # 30s interval, LIVE
    python -m xtrade.workflow.kill_switch_loop --interval 10
    python -m xtrade.workflow.kill_switch_loop --mode PAPER
    python -m xtrade.workflow.kill_switch_loop --once              # single check, exit
    python -m xtrade.workflow.kill_switch_loop --quiet              # only log state changes
    python -m xtrade.workflow.kill_switch_loop --log-file daemon.log
    python -m xtrade.workflow.kill_switch_loop --no-auto-flat       # detect-only, don't close

Exit codes (mainly for ``--once`` mode used by cron / Task Scheduler):
    0  armed (kill switch did NOT trip this tick)
    2  tripped (kill switch trip — caller should inspect kill_switch_state.json)
"""
from __future__ import annotations

import argparse
import sys
import time
import traceback
from datetime import UTC, datetime
from typing import Optional

from xtrade.config import DEFAULTS
from xtrade.engineering.health import run_all_checks, write_heartbeat
from xtrade.risk.dd_circuit import auto_flatten_if_breached
from xtrade.risk.kill_switch import (
    check_kill_switch,
    force_flat_all,
    is_persistent_override_active,
)


def _log(msg: str, log_file: Optional[str] = None):
    ts = datetime.now(UTC).isoformat()
    line = f"[{ts}] {msg}"
    print(line, flush=True)
    if log_file:
        try:
            with open(log_file, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass


def tick(mode: str = "LIVE", *,
          symbol: Optional[str] = None,
          max_daily_loss: Optional[float] = None,
          max_consec_losses: Optional[int] = None,
          auto_flat: bool = True,
          log_file: Optional[str] = None,
          quiet_armed: bool = False) -> str:
    """Run a single daemon tick. Returns 'ARMED' or 'TRIPPED'.

    If the kill switch is not currently tripped but conditions say it should be,
    calls ``force_flat_all`` (unless ``auto_flat=False``). If already tripped
    via the persistent state file, just logs and returns.
    """
    symbol = symbol or DEFAULTS.symbol
    log_path = DEFAULTS.paper_trade_log_file if mode == "PAPER" else DEFAULTS.trade_log_file

    # Always write the heartbeat first so a partial tick (e.g. MT5 timeout
    # in the middle of the check) still leaves a fresh "I'm alive" trace
    # for the dashboard. State is updated below before write_heartbeat
    # would be called again at the END of the tick.
    write_heartbeat(state="TICK_START", extra={"mode": mode, "symbol": symbol})

    # 1. Persistent override already set?
    persistent_tripped, persistent_state = is_persistent_override_active()
    if persistent_tripped:
        if not quiet_armed:
            reason = (persistent_state or {}).get("reason", "?")
            ts = (persistent_state or {}).get("ts_tripped", "?")
            _log(f"[{mode}] TRIPPED (persistent) — reason={reason!r}  tripped_at={ts}", log_file)
        write_heartbeat(state="TRIPPED", extra={"mode": mode, "symbol": symbol,
                                                  "reason": "persistent"})
        return "TRIPPED"

    # 2. Run the kill-switch check against the right log
    ok, reason = check_kill_switch(
        trade_log_file=log_path,
        max_daily_loss=max_daily_loss,
        max_consec_losses=max_consec_losses,
    )

    # 2b. Section 2 — unrealized-DD circuit. May auto-flatten on FLATTEN tier.
    if ok:
        dd_verdict, flatten_result = auto_flatten_if_breached(
            mode=mode, symbol=symbol,
        )
        if not dd_verdict.allow:
            _log(f"[{mode}] DD CIRCUIT — {dd_verdict.reason}", log_file)
            if flatten_result is not None:
                _log(f"[{mode}] DD CIRCUIT auto-flatten — {flatten_result['summary']}",
                     log_file)
            write_heartbeat(state="TRIPPED",
                            extra={"mode": mode, "symbol": symbol,
                                   "reason": f"dd_circuit:{dd_verdict.status}",
                                   "dd_pct": round(dd_verdict.dd_pct, 4)})
            return "TRIPPED"
        elif dd_verdict.status == "WARN" and not quiet_armed:
            _log(f"[{mode}] DD CIRCUIT — {dd_verdict.reason}", log_file)

    # 2c. Section 2 — infrastructure health (mt5, heartbeat, clock).
    # Skip the heartbeat sub-check here: we ARE the heartbeat writer, so
    # checking our own freshness is circular. The dashboard/execution path
    # is what cares about heartbeat staleness.
    health = run_all_checks(skip_heartbeat=True)
    if not health.ok:
        failed = ", ".join(f"{c.name}: {c.reason}" for c in health.failed)
        _log(f"[{mode}] HEALTH FAIL — {failed}", log_file)
        # Health failures do NOT trip the persistent kill switch — they're
        # recoverable. Just stay armed but flag in the heartbeat.
        write_heartbeat(state="ARMED_DEGRADED",
                        extra={"mode": mode, "symbol": symbol,
                               "health_failed": [c.name for c in health.failed]})

    if ok:
        # P1.5 — when armed, manage open positions (break-even -> trail ->
        # partial-TP). Gated so a default LIVE deployment
        # (enable_live_management=False) does no extra work; best-effort so a
        # management error can never break the kill-switch tick.
        if mode == "PAPER" or DEFAULTS.enable_live_management:
            try:
                from xtrade.workflow.live_management import (
                    fetch_management_context, manage_open_positions,
                )
                ctx = fetch_management_context(symbol)
                if ctx is not None:
                    mgmt = manage_open_positions(mode=mode, symbol=symbol, **ctx)
                    if mgmt.get("managed"):
                        tickets = [m["ticket"] for m in mgmt["managed"]]
                        _log(f"[{mode}] MANAGE — {len(tickets)} position(s) updated: {tickets}",
                             log_file)
            except Exception as exc:
                _log(f"[{mode}] manage_open_positions error (non-fatal): {exc}", log_file)
        if not quiet_armed:
            _log(f"[{mode}] ARMED — {reason}", log_file)
        if health.ok:
            write_heartbeat(state="ARMED", extra={"mode": mode, "symbol": symbol})
        return "ARMED"

    # 3. Tripped on conditions but no persistent state. Auto-flat if allowed.
    _log(f"[{mode}] TRIP DETECTED — {reason}", log_file)
    if auto_flat:
        try:
            result = force_flat_all(
                mode=mode, symbol=symbol,
                reason=f"Daemon auto-trip: {reason}",
            )
            _log(f"[{mode}] FORCE_FLAT_ALL — {result['summary']}", log_file)
            for r in result["closed"]:
                tag = "ok" if r["ok"] else "FAIL"
                _log(f"    {tag}  #{r['ticket']}: {r['message']}", log_file)
        except Exception as exc:
            _log(f"[{mode}] FORCE_FLAT_ALL failed: {exc}", log_file)
            traceback.print_exc(file=sys.stderr)
    else:
        _log(f"[{mode}] auto-flat disabled (detect-only); persistent state NOT written", log_file)

    write_heartbeat(state="TRIPPED",
                    extra={"mode": mode, "symbol": symbol,
                           "reason": f"kill_switch:{reason}"})
    return "TRIPPED"


def run(interval: float = 30.0,
        mode: str = "LIVE",
        symbol: Optional[str] = None,
        max_daily_loss: Optional[float] = None,
        max_consec_losses: Optional[int] = None,
        auto_flat: bool = True,
        once: bool = False,
        log_file: Optional[str] = None,
        quiet: bool = False) -> int:
    """Main loop. Returns the process exit code (0 armed, 2 tripped).

    ``quiet=True`` suppresses per-tick "ARMED" log lines but still reports
    state changes and trips.
    """
    _log(f"daemon start mode={mode} symbol={symbol or DEFAULTS.symbol} "
         f"interval={interval}s auto_flat={auto_flat} once={once}", log_file)

    last_state = None
    try:
        while True:
            try:
                state = tick(
                    mode=mode, symbol=symbol,
                    max_daily_loss=max_daily_loss,
                    max_consec_losses=max_consec_losses,
                    auto_flat=auto_flat,
                    log_file=log_file,
                    quiet_armed=(quiet and last_state == "ARMED"),
                )
            except Exception as exc:
                _log(f"tick error (will retry next interval): {exc}", log_file)
                traceback.print_exc(file=sys.stderr)
                state = last_state or "ARMED"

            if state != last_state and last_state is not None:
                _log(f"STATE CHANGE: {last_state} -> {state}", log_file)
            last_state = state

            if once:
                return 0 if state == "ARMED" else 2

            try:
                time.sleep(interval)
            except KeyboardInterrupt:
                raise
    except KeyboardInterrupt:
        _log("daemon shutdown (Ctrl+C)", log_file)
        return 0


# ─── CLI ──────────────────────────────────────────────────────────────────────

def _cli():
    p = argparse.ArgumentParser(
        prog="python -m xtrade.workflow.kill_switch_loop",
        description="Background kill-switch daemon: polls check_kill_switch and "
                    "force-flats on trip. See module docstring.",
    )
    p.add_argument("--interval", type=float, default=30.0,
                    help="Poll interval in seconds (default 30)")
    p.add_argument("--mode", choices=["LIVE", "PAPER"], default="LIVE",
                    help="LIVE checks winter_trade_log; PAPER checks paper_trade_log")
    p.add_argument("--symbol", default=None,
                    help="Override DEFAULTS.symbol (e.g. GOLDm#)")
    p.add_argument("--max-daily-loss", type=float, default=None,
                    help="Override Settings.max_daily_loss (USD)")
    p.add_argument("--max-consec-losses", type=int, default=None,
                    help="Override Settings.max_consec_losses")
    p.add_argument("--once", action="store_true",
                    help="Single check then exit (0=armed, 2=tripped). For cron / Task Scheduler.")
    p.add_argument("--no-auto-flat", action="store_true",
                    help="Detect only — do NOT call force_flat_all on trip. State file NOT written.")
    p.add_argument("--quiet", action="store_true",
                    help="Suppress per-tick ARMED logs; still print state changes and trips.")
    p.add_argument("--log-file", default=None,
                    help="Also append daemon output to this file.")
    args = p.parse_args()

    return run(
        interval=args.interval,
        mode=args.mode,
        symbol=args.symbol,
        max_daily_loss=args.max_daily_loss,
        max_consec_losses=args.max_consec_losses,
        auto_flat=not args.no_auto_flat,
        once=args.once,
        log_file=args.log_file,
        quiet=args.quiet,
    )


if __name__ == "__main__":
    sys.exit(_cli())
