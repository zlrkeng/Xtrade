"""JSON log rotation tests (Section 4).

Covers:
- ``append_record`` writes via secure_write_json (atomic + chmod 0o600 on POSIX)
- Rotation triggers on max_records OR max_bytes
- Backups numbered ``<base>.1.json`` ... ``<base>.N.json``
- ``backup_count`` boundary: oldest rotated off, never exceeded
- ``keep_after_rotate``: tail carries forward into the new active file
- ``load_log_with_history`` reconstructs full timeline oldest → newest
- ``cleanup_backups`` removes orphans from a previous higher backup_count
- Failure modes: unserializable record returns False, leaves disk untouched
- Integration with ``save_trade_log``: full round-trip through rotation
"""
from __future__ import annotations

import json
import os
import sys
import tempfile

from tests._helpers import TestRunner
from xtrade.engineering.log_rotation import (
    JSONLogRotator, RotationPolicy, append_record, cleanup_backups,
    load_log_with_history, rotate,
)
from xtrade.engineering.secure_io import SECURE_FILE_MODE, current_permissions


def _tmp(name: str) -> str:
    return os.path.join(tempfile.gettempdir(), f"xtrade_logrot_{name}_{os.getpid()}.json")


def _cleanup(*paths):
    for p in paths:
        if p and os.path.exists(p):
            try:
                os.remove(p)
            except OSError:
                pass


def _backups(base: str, max_n: int = 5) -> list[str]:
    root, ext = os.path.splitext(base)
    return [f"{root}.{n}{ext}" for n in range(1, max_n + 1)]


def main():
    r = TestRunner("log_rotation")

    base = _tmp("base")
    backups = _backups(base, 5)
    _cleanup(base, *backups)

    # ─── append_record happy path ───────────────────────────────────────────
    pol = RotationPolicy(max_records=3, max_bytes=10_000, backup_count=2,
                          keep_after_rotate=0)
    report = append_record(base, {"i": 1}, policy=pol)
    r.case("first append: appended True",
           condition=report.get("appended") is True)
    r.case("first append: not rotated",
           condition=report.get("rotated") is False)
    r.case("file exists after first append",
           condition=os.path.exists(base))
    if os.name == "posix":
        r.case("POSIX: file at 0o600",
               got=current_permissions(base), expected=SECURE_FILE_MODE)

    append_record(base, {"i": 2}, policy=pol)
    append_record(base, {"i": 3}, policy=pol)
    with open(base, encoding="utf-8") as f:
        active = json.load(f)
    r.case("3 records in active file (at cap)",
           got=len(active), expected=3)
    r.case(".1 backup not created yet (cap not exceeded)",
           condition=not os.path.exists(backups[0]))

    # ─── Rotation on max_records ────────────────────────────────────────────
    report = append_record(base, {"i": 4}, policy=pol)
    r.case("4th record triggers rotation",
           condition=report.get("rotated") is True)
    r.case(".1 backup now exists",
           condition=os.path.exists(backups[0]))
    with open(backups[0], encoding="utf-8") as f:
        archived = json.load(f)
    r.case("archived backup contains all 4 records",
           got=len(archived), expected=4)
    with open(base, encoding="utf-8") as f:
        active = json.load(f)
    r.case("active file empty after rotation (keep_after_rotate=0)",
           got=len(active), expected=0)
    if os.name == "posix":
        r.case("POSIX: backup also at 0o600",
               got=current_permissions(backups[0]),
               expected=SECURE_FILE_MODE)

    # ─── Backup numbering: .1 → .2 on next rotation ─────────────────────────
    for i in range(5, 9):  # 4 more records → another rotation
        append_record(base, {"i": i}, policy=pol)
    r.case(".1 backup exists after second rotation",
           condition=os.path.exists(backups[0]))
    r.case(".2 backup exists after second rotation",
           condition=os.path.exists(backups[1]))
    # Older content shifted to .2; newer rotation content is now .1
    with open(backups[1], encoding="utf-8") as f:
        oldest_archived = json.load(f)
    r.case(".2 contains the OLDEST rotation (records 1-4)",
           got=[rec["i"] for rec in oldest_archived],
           expected=[1, 2, 3, 4])

    # ─── backup_count enforcement: third rotation drops the oldest ─────────
    for i in range(9, 13):  # 4 more → third rotation
        append_record(base, {"i": i}, policy=pol)
    r.case(".1 backup still exists",
           condition=os.path.exists(backups[0]))
    r.case(".2 backup still exists",
           condition=os.path.exists(backups[1]))
    r.case(".3 backup NOT kept (backup_count=2)",
           condition=not os.path.exists(backups[2]))

    # ─── keep_after_rotate carries forward the tail ─────────────────────────
    _cleanup(base, *backups)
    pol_keep = RotationPolicy(max_records=3, max_bytes=10_000,
                                backup_count=2, keep_after_rotate=1)
    for i in range(1, 5):  # 4 records, rotates on the 4th
        append_record(base, {"i": i}, policy=pol_keep)
    with open(base, encoding="utf-8") as f:
        active = json.load(f)
    r.case("keep_after_rotate=1: active carries the most recent record",
           got=[rec["i"] for rec in active], expected=[4])

    # ─── Rotation on max_bytes ──────────────────────────────────────────────
    _cleanup(base, *backups)
    pol_bytes = RotationPolicy(max_records=10_000, max_bytes=200,
                                backup_count=2, keep_after_rotate=0)
    # Each record encodes to maybe ~20-25 bytes inside an array. ~10 records
    # should breach 200 bytes.
    rotated_at = None
    for i in range(1, 25):
        rep = append_record(base, {"i": i, "tag": "x" * 5}, policy=pol_bytes)
        if rep.get("rotated"):
            rotated_at = i
            break
    r.case("max_bytes triggers rotation independently of record count",
           condition=rotated_at is not None and rotated_at < 25)

    # ─── load_log_with_history reconstructs oldest → newest ─────────────────
    _cleanup(base, *backups)
    pol_h = RotationPolicy(max_records=2, max_bytes=10_000,
                            backup_count=3, keep_after_rotate=0)
    for i in range(1, 10):
        append_record(base, {"i": i}, policy=pol_h)
    history = load_log_with_history(base, policy=pol_h)
    # All inserted records should be present (some may live in archives that
    # were rotated off, but the most recent backups should still hold them).
    seen = [rec["i"] for rec in history]
    r.case("load_log_with_history returns records in oldest → newest order",
           condition=seen == sorted(seen))
    r.case("history covers most of the inserted records",
           condition=len(history) >= 6)  # backup_count=3 × 2 + tail

    # ─── cleanup_backups removes orphans beyond backup_count ────────────────
    # Manually create an orphaned .4 backup (simulating an old config with
    # higher backup_count).
    orphan = _backups(base, 5)[3]  # .4
    with open(orphan, "w") as f:
        json.dump([], f)
    removed = cleanup_backups(base, policy=pol_h)
    r.case("cleanup_backups removes orphan beyond backup_count",
           condition=(removed >= 1 and not os.path.exists(orphan)))

    # ─── Failure: unserializable record ─────────────────────────────────────
    _cleanup(base, *_backups(base, 5))
    append_record(base, {"i": 1}, policy=pol)  # write a known-good baseline
    report = append_record(base, {1, 2, 3}, policy=pol)  # set → not JSON
    r.case("unserializable record: appended=False",
           condition=report.get("appended") is False)
    with open(base, encoding="utf-8") as f:
        active = json.load(f)
    r.case("existing file content preserved on serialization failure",
           condition=(len(active) == 1 and active[0] == {"i": 1}))

    # ─── force rotate() ─────────────────────────────────────────────────────
    _cleanup(base, *_backups(base, 5))
    for i in range(1, 4):
        append_record(base, {"i": i}, policy=pol)
    rep = rotate(base, policy=pol)
    r.case("force rotate() returns rotated=True",
           condition=rep.get("rotated") is True)
    r.case("force rotate() moved active into .1",
           condition=os.path.exists(_backups(base, 5)[0]))
    with open(base, encoding="utf-8") as f:
        post = json.load(f)
    r.case("active is empty after forced rotate (keep_after_rotate=0)",
           got=len(post), expected=0)

    # ─── Integration: save_trade_log routes through rotation ────────────────
    from xtrade.engineering.persistence import save_trade_log, load_log
    trade_log = _tmp("trade_log")
    trade_backups = _backups(trade_log, 5)
    _cleanup(trade_log, *trade_backups)

    # Build a small policy by overriding DEFAULTS for this round-trip.
    from xtrade.config import DEFAULTS
    orig_max = DEFAULTS.log_max_records
    try:
        DEFAULTS.log_max_records = 3
        for i in range(1, 6):
            save_trade_log({"ticket": i, "signal": "BUY"},
                           trade_log_file=trade_log)
        r.case("save_trade_log rotated trade-log .1 archive",
               condition=os.path.exists(trade_backups[0]))
        active = load_log(trade_log)
        r.case("save_trade_log active <= log_max_records",
               condition=len(active) <= 3)
        history = load_log_with_history(trade_log)
        seen_tickets = sorted(rec["ticket"] for rec in history)
        r.case("save_trade_log history covers all inserted tickets",
               got=seen_tickets, expected=[1, 2, 3, 4, 5])
    finally:
        DEFAULTS.log_max_records = orig_max

    # Cleanup
    _cleanup(base, trade_log, *_backups(base, 5), *trade_backups)
    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
