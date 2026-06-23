"""Tests for the Analyst watcher's trigger policy (pure, deterministic).

Drives WatchState.evaluate with synthetic (closed_count, date) observations — no
clock, no IO, no Analyst run — and asserts the on-close + daily-heartbeat decisions,
including baseline-on-start and log-rotation resilience.
"""
from __future__ import annotations

import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "tools"))

from tests._helpers import TestRunner
from analyst_watcher import WatchState

_DA, _DB = "2026-06-23", "2026-06-24"


def main() -> int:
    r = TestRunner("analyst_watcher")

    # First poll -> baseline (no historical close report) + one initial heartbeat
    s = WatchState()
    r.case("first poll -> heartbeat only (baseline, no historical close)",
           got=s.evaluate(5, _DA), expected=["heartbeat"])
    r.case("baseline count recorded", got=s.last_count, expected=5)
    r.case("same day, no change -> no trigger", got=s.evaluate(5, _DA), expected=[])
    r.case("same day, +2 closes -> close", got=s.evaluate(7, _DA), expected=["close"])
    r.case("new day, no new close -> heartbeat", got=s.evaluate(7, _DB), expected=["heartbeat"])
    r.case("same new day again -> no trigger", got=s.evaluate(7, _DB), expected=[])

    # New day AND a new close -> both fire (close first, then heartbeat)
    s2 = WatchState()
    s2.evaluate(10, _DA)                                  # baseline + initial heartbeat
    r.case("new day + new close -> [close, heartbeat]",
           got=s2.evaluate(12, _DB), expected=["close", "heartbeat"])

    # Log rotation / reset (count shrinks) -> rebaseline WITHOUT firing a close
    s3 = WatchState()
    s3.evaluate(10, _DA)
    r.case("count shrink (rotation) -> no false close", got=s3.evaluate(3, _DA), expected=[])
    r.case("rebaselined to the shrunk count", got=s3.last_count, expected=3)

    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
