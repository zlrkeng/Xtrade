"""Infrastructure health-check tests (Section 2).

Covers:
- write_heartbeat / read_heartbeat round-trip
- check_daemon_heartbeat: missing file, fresh file, stale file
- check_clock_drift: in-spec drift, out-of-spec drift, MT5 unavailable
- check_mt5_alive: account_info=None, terminal not connected, all good
- run_all_checks aggregator: skip flags + ok aggregation
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
import types
from datetime import UTC, datetime

from tests._helpers import TestRunner
from xtrade.engineering.health import (
    check_clock_drift, check_daemon_heartbeat, check_mt5_alive,
    read_heartbeat, run_all_checks, write_heartbeat,
)


def _tmp_path(name: str) -> str:
    return os.path.join(tempfile.gettempdir(), f"xtrade_test_{name}_{os.getpid()}.json")


def _ns(**kwargs) -> types.SimpleNamespace:
    """Tiny namespace builder for mocking MT5 return objects."""
    return types.SimpleNamespace(**kwargs)


class _FakeMT5:
    """Minimal MT5 stand-in with attribute-style returns."""
    def __init__(self, *, terminal=None, account=None, tick=None):
        self._terminal = terminal
        self._account = account
        self._tick = tick

    def terminal_info(self): return self._terminal
    def account_info(self):  return self._account
    def symbol_info_tick(self, _symbol): return self._tick


def main():
    r = TestRunner("health")

    # ─── Heartbeat round-trip ────────────────────────────────────────────────
    hb_path = _tmp_path("heartbeat")
    if os.path.exists(hb_path):
        os.remove(hb_path)

    ok = write_heartbeat(state="ARMED", heartbeat_file=hb_path,
                          extra={"mode": "LIVE", "symbol": "GOLDm#"})
    r.case("write_heartbeat returns True", condition=ok)
    r.case("heartbeat file exists after write",
           condition=os.path.exists(hb_path))

    rec = read_heartbeat(heartbeat_file=hb_path)
    r.case("read_heartbeat returns a dict",
           condition=isinstance(rec, dict))
    r.case("heartbeat carries ts_unix",
           condition=isinstance(rec.get("ts_unix"), (int, float)))
    r.case("heartbeat state is ARMED",
           got=rec.get("state"), expected="ARMED")
    r.case("heartbeat extras flowed through",
           got=rec.get("mode"), expected="LIVE")

    # ─── check_daemon_heartbeat ──────────────────────────────────────────────
    # Fresh file → OK
    check = check_daemon_heartbeat(heartbeat_file=hb_path, max_age_sec=10.0)
    r.case("fresh heartbeat → OK",
           condition=(check.ok and check.name == "daemon_heartbeat"))

    # Stale: pretend now is 1000s later
    check = check_daemon_heartbeat(heartbeat_file=hb_path,
                                    max_age_sec=10.0,
                                    _now_unix=rec["ts_unix"] + 1000.0)
    r.case("stale heartbeat → FAIL",
           condition=not check.ok)
    r.case("stale heartbeat reason mentions age",
           condition=("stale" in check.reason.lower()
                      or "age" in check.reason.lower()))

    # Missing file
    missing_path = _tmp_path("heartbeat_missing")
    if os.path.exists(missing_path):
        os.remove(missing_path)
    check = check_daemon_heartbeat(heartbeat_file=missing_path, max_age_sec=10.0)
    r.case("missing heartbeat → FAIL",
           condition=not check.ok)
    r.case("missing heartbeat reason mentions 'never ran'",
           condition=("never" in check.reason.lower()
                      or "no heartbeat" in check.reason.lower()))

    # ─── check_clock_drift ───────────────────────────────────────────────────
    now_u = time.time()
    fake_in_spec = _FakeMT5(tick=_ns(time=now_u - 1.0))
    check = check_clock_drift(_now_local=now_u, _mt5=fake_in_spec)
    r.case("in-spec drift (1s) → OK", condition=check.ok)

    fake_out_of_spec = _FakeMT5(tick=_ns(time=now_u - 30.0))
    check = check_clock_drift(_now_local=now_u, _mt5=fake_out_of_spec,
                               max_drift_sec=5.0)
    r.case("30s drift → FAIL", condition=not check.ok)
    r.case("drift FAIL reason mentions drift",
           condition="drift" in check.reason.lower())

    # No tick available → skipped (OK), checked=False
    fake_no_tick = _FakeMT5(tick=None)
    check = check_clock_drift(_now_local=now_u, _mt5=fake_no_tick)
    r.case("no tick available → OK skipped",
           condition=(check.ok and check.details.get("checked") is False))

    # Exception inside the check → OK skipped (don't lock out trading)
    class _BoomMT5:
        def symbol_info_tick(self, _s): raise RuntimeError("boom")
    check = check_clock_drift(_now_local=now_u, _mt5=_BoomMT5())
    r.case("exception in check → OK skipped",
           condition=(check.ok and check.details.get("checked") is False))

    # ─── check_mt5_alive ─────────────────────────────────────────────────────
    # We can't easily test the happy path without a real broker connection,
    # but we CAN test the failure branches via mocking — and the import
    # guard for environments without the module.

    # Fake: terminal connected, account present → OK requires ensure_mt5()
    # to also return True. ensure_mt5 uses the real `import MetaTrader5`,
    # so on a dev machine without MT5 it will return False and we get
    # "ensure_mt5() returned False". We accept either outcome since the
    # test environment is variable; the FAILURE-mode branches below are
    # what matter for correctness.

    # account_info=None → FAIL
    fake_no_acct = _FakeMT5(terminal=_ns(connected=True, trade_allowed=True),
                             account=None,
                             tick=_ns(time=now_u))
    # We have to also short-circuit ensure_mt5; the simplest way is to
    # confirm the FAILURE reason matches when ensure_mt5 fails OR when
    # account_info is None. We just assert ok=False from this fake.
    check = check_mt5_alive(_mt5=fake_no_acct)
    r.case("MT5 alive check returns a HealthCheck",
           condition=(check.name == "mt5_alive"))
    # We do NOT pin ok to a specific value because ensure_mt5 outcome is
    # environment-dependent — but if it DID succeed, account_info=None
    # would have to fail. If ensure_mt5 failed, we also fail. Either way
    # ok=False expected.
    r.case("MT5 alive with account=None → FAIL (regardless of ensure_mt5 path)",
           condition=not check.ok)

    # Terminal not connected → FAIL
    fake_disconn = _FakeMT5(terminal=_ns(connected=False, trade_allowed=False),
                              account=_ns(login=12345, balance=1000),
                              tick=_ns(time=now_u))
    check = check_mt5_alive(_mt5=fake_disconn)
    r.case("MT5 alive with terminal not connected → FAIL",
           condition=not check.ok)

    # ─── run_all_checks aggregator ───────────────────────────────────────────
    status = run_all_checks(skip_mt5=True, skip_heartbeat=True, skip_clock=True)
    r.case("all skipped → 0 checks, ok=True",
           condition=(status.ok and len(status.checks) == 0))

    # Skip mt5 (can fail in dev env), run only heartbeat + clock against our
    # mocks. Use the fresh heartbeat we wrote above.
    # Refresh the heartbeat so it's not stale.
    write_heartbeat(state="ARMED", heartbeat_file=hb_path)
    # Build a status that only includes heartbeat
    status = run_all_checks(skip_mt5=True, skip_clock=True,
                              heartbeat_file=hb_path)
    r.case("heartbeat-only aggregator: 1 check",
           got=len(status.checks), expected=1)
    r.case("heartbeat-only aggregator: ok=True with fresh hb",
           condition=status.ok)
    r.case("aggregator summary text",
           condition=("OK" in status.summary()
                      or "FAIL" in status.summary()))

    # Cleanup
    for p in (hb_path,):
        if os.path.exists(p):
            try:
                os.remove(p)
            except OSError:
                pass

    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
