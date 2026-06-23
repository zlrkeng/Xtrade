#!/usr/bin/env python
"""Post-Trade Analyst watcher — decoupled, read-only after-close + daily trigger.

Reacts to the trade log the engine already writes: polls every --interval seconds,
and when a NEW closed trade appears (or once per calendar day as a heartbeat),
invokes the read-only Post-Trade Analyst to generate a report.

PHYSICAL ISOLATION (the doctrine): this is a SEPARATE process. It never imports or
touches the engine's decision/execution path, never blocks close_pos, and adds ZERO
latency to the live execution thread — it only READS the trade log (+ market data for
the regime, via the Analyst) and writes report artifacts under tools/reports/.

Trigger policy: every new close, PLUS a once-per-calendar-day heartbeat (so quiet days
still get a regime/equity snapshot). Baseline-on-start: historical closes are NOT
re-reported (the first poll sets the baseline + fires one initial heartbeat).

USAGE (run from the engine root, e.g. C:\\Xtrade; launch alongside the engine):
    python tools/analyst_watcher.py                    # poll the live log every 30s
    python tools/analyst_watcher.py --interval 60
    python tools/analyst_watcher.py --once             # single evaluate+act cycle (manual/test)
    python tools/analyst_watcher.py --once --no-report # dry-run (don't persist a report)
"""
from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))   # import the sibling tool
import post_trade_analyst as pta
from xtrade.config import Settings, DEFAULTS
from xtrade.engineering.persistence import load_log

POLL_INTERVAL = 30   # seconds — responsive for post-trade review; gentle on disk I/O


class WatchState:
    """Pure trigger-decision core (no clock, no IO) so the policy is unit-testable.

    ``evaluate(closed_count, today)`` -> list of trigger reasons (``"close"`` and/or
    ``"heartbeat"``), updating internal state:
      * Baseline-on-start: the first observation sets the close baseline WITHOUT
        firing (historical closes are not re-reported) and fires one initial heartbeat.
      * A growing closed-count fires ``"close"``; a shrinking one (log rotation/reset)
        re-baselines without firing.
      * ``"heartbeat"`` fires once per calendar day (including the first run).
    """
    def __init__(self):
        self.last_count = None
        self.last_heartbeat_date = None

    def evaluate(self, closed_count, today):
        reasons = []
        if self.last_count is None:
            self.last_count = closed_count            # baseline; no report for history
        elif closed_count > self.last_count:
            reasons.append("close")
            self.last_count = closed_count
        elif closed_count < self.last_count:
            self.last_count = closed_count            # rotation/reset -> rebaseline, no fire
        if self.last_heartbeat_date != today:
            reasons.append("heartbeat")
            self.last_heartbeat_date = today
        return reasons


def _closed_count(log_path):
    """Number of definitive closed trades in the log (PARTIAL_TP excluded), via the
    Analyst's own classifier so the count matches what it will bucket. Resilient:
    any read failure -> 0 (the loop simply doesn't trigger this tick)."""
    try:
        return len(pta._closed(load_log(log_path) or []))
    except Exception:
        return 0


def _run_analyst(log_path, symbol, reason, no_report):
    """Invoke the read-only Analyst (best-effort — a failure never propagates)."""
    argv = ["--log", str(log_path), "--symbol", symbol]
    if no_report:
        argv.append("--no-report")
    print(f"\n[{datetime.now().isoformat(timespec='seconds')}] trigger={reason} "
          f"-> Post-Trade Analyst", flush=True)
    try:
        pta.main(argv)
    except SystemExit:
        pass
    except Exception as e:
        print(f"[analyst run failed: {type(e).__name__}: {e}]", flush=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Decoupled read-only Post-Trade Analyst watcher.")
    ap.add_argument("--log", default=None, help="trade log path (default: DEFAULTS.trade_log_file)")
    ap.add_argument("--symbol", default=None, help="symbol for the regime read (default: settings.symbol)")
    ap.add_argument("--interval", type=int, default=POLL_INTERVAL, help="poll seconds (default 30)")
    ap.add_argument("--once", action="store_true", help="run a single evaluate+act cycle then exit")
    ap.add_argument("--no-report", action="store_true", help="dry-run: don't persist report artifacts")
    args = ap.parse_args(argv)

    log_path = args.log or DEFAULTS.trade_log_file
    symbol = args.symbol or Settings().symbol
    state = WatchState()
    print(f"[analyst_watcher] polling '{log_path}' every {args.interval}s "
          f"(on-close + daily heartbeat). Read-only; Ctrl-C to stop.", flush=True)
    while True:
        try:
            today = datetime.now().date().isoformat()
            for reason in state.evaluate(_closed_count(log_path), today):
                _run_analyst(log_path, symbol, reason, args.no_report)
        except Exception as e:
            print(f"[watcher tick error: {type(e).__name__}: {e}]", flush=True)
        if args.once:
            break
        try:
            time.sleep(args.interval)
        except KeyboardInterrupt:
            print("\n[analyst_watcher] stopped.", flush=True)
            break
    return 0


if __name__ == "__main__":
    sys.exit(main())
