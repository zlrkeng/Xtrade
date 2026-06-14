"""Secure-I/O tests (Section 3).

Covers:
- ``secure_write_json`` atomic write + chmod
- Permissions are 0o600 on POSIX (skipped on Windows with a clear note)
- Atomic semantics: a failed serialization leaves the existing file untouched
- ``enforce_strict_permissions`` is idempotent and graceful on missing file
- ``harden_default_state_files`` walks every known state file path
- Persistence writes route through the helper (round-trip via save_trade_log)
"""
from __future__ import annotations

import json
import os
import stat
import sys
import tempfile

from tests._helpers import TestRunner
from xtrade.engineering.secure_io import (
    SECURE_FILE_MODE, current_permissions, enforce_strict_permissions,
    harden_default_state_files, secure_write_json,
)


def _tmp(name: str) -> str:
    return os.path.join(tempfile.gettempdir(), f"xtrade_secio_{name}_{os.getpid()}.json")


def _cleanup(*paths):
    for p in paths:
        if p and os.path.exists(p):
            try:
                os.remove(p)
            except OSError:
                pass


def main():
    r = TestRunner("secure_io")
    p = _tmp("primary")
    p2 = _tmp("secondary")
    _cleanup(p, p + ".tmp", p2)

    # ─── secure_write_json: basic write ──────────────────────────────────────
    ok = secure_write_json(p, {"a": 1, "b": [2, 3]})
    r.case("secure_write_json returns True on success", condition=ok)
    r.case("file exists after write", condition=os.path.exists(p))

    with open(p, encoding="utf-8") as f:
        data = json.load(f)
    r.case("file content matches payload",
           got=data, expected={"a": 1, "b": [2, 3]})

    # ─── Atomic: serialization failure must not touch existing file ──────────
    # Write a known-good payload first.
    secure_write_json(p, {"sentinel": "keep_me"})
    # Now try to write an unserializable object (sets aren't JSON).
    ok = secure_write_json(p, {1, 2, 3})
    r.case("non-serializable payload returns False", condition=not ok)
    with open(p, encoding="utf-8") as f:
        data = json.load(f)
    r.case("existing file content preserved on serialization failure",
           got=data, expected={"sentinel": "keep_me"})

    # ─── Permissions: POSIX → 0o600, Windows → graceful no-op ────────────────
    secure_write_json(p, {"x": 1})
    mode = current_permissions(p)
    if os.name == "posix":
        r.case("POSIX: file has 0o600 permissions",
               got=mode, expected=SECURE_FILE_MODE)
    else:
        # Windows: chmod can't enforce read-restrictions. We just want the
        # write to have succeeded.
        r.case("Windows: write succeeded (permissions are advisory)",
               condition=mode is not None)

    # ─── enforce_strict_permissions: idempotent + missing-file safe ─────────
    if os.name == "posix":
        os.chmod(p, 0o644)
        applied = enforce_strict_permissions(p)
        r.case("POSIX: enforce_strict_permissions returns True on existing file",
               condition=applied)
        r.case("POSIX: permissions reset to 0o600",
               got=current_permissions(p), expected=SECURE_FILE_MODE)
    else:
        # On Windows the helper returns False (best-effort signal) even
        # though the call doesn't raise.
        applied = enforce_strict_permissions(p)
        r.case("Windows: enforce_strict_permissions returns False (advisory)",
               condition=applied is False)

    missing = _tmp("does_not_exist")
    _cleanup(missing)
    r.case("missing file: enforce returns False",
           condition=enforce_strict_permissions(missing) is False)
    r.case("missing file: current_permissions returns None",
           condition=current_permissions(missing) is None)

    # ─── harden_default_state_files walks the known list ─────────────────────
    report = harden_default_state_files()
    r.case("harden_default_state_files returns a dict",
           condition=isinstance(report, dict))
    # The exact size depends on the Settings layout; we just sanity-check
    # it contains the trade-log path.
    from xtrade.config import DEFAULTS
    r.case("harden report includes trade_log_file path",
           condition=DEFAULTS.trade_log_file in report)
    r.case("harden report includes kill_switch_state_file path",
           condition=DEFAULTS.kill_switch_state_file in report)

    # ─── persistence.save_trade_log routes through secure_write_json ─────────
    from xtrade.engineering.persistence import load_log, save_trade_log
    log_path = _tmp("trade_log")
    _cleanup(log_path)
    save_trade_log({"ticket": 1, "signal": "BUY"}, trade_log_file=log_path)
    save_trade_log({"ticket": 2, "signal": "SELL"}, trade_log_file=log_path)
    logs = load_log(log_path)
    r.case("save_trade_log appended both records",
           got=len(logs), expected=2)
    r.case("save_trade_log preserves ticket order",
           got=[t["ticket"] for t in logs], expected=[1, 2])
    if os.name == "posix":
        r.case("POSIX: trade log has 0o600 permissions",
               got=current_permissions(log_path), expected=SECURE_FILE_MODE)
    else:
        r.case("Windows: trade log was written",
               condition=os.path.exists(log_path))

    # Cleanup
    _cleanup(p, p2, log_path)
    return r.finish()


if __name__ == "__main__":
    import sys
    sys.exit(main())
