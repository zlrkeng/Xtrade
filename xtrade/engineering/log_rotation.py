"""JSON log rotation — bounded growth for the firm's append-only state.

Why not ``logging.handlers.RotatingFileHandler`` directly
--------------------------------------------------------
``RotatingFileHandler`` is designed for line-based text logs (one record
per ``\\n``). The firm's trade log and volume-monitor log are stored as
a single top-level JSON array so they can be loaded with one
``json.load`` and consumed by ``calc_full_trade_stats`` without a custom
parser. Splitting an array mid-element on a size boundary corrupts the
file. This module mirrors RotatingFileHandler's *semantics* — bounded
size, numeric backup suffixes, atomic swap — while preserving JSON-array
validity at every rotation point.

Rotation semantics
------------------
Each call to :func:`append_record` (or :meth:`JSONLogRotator.append`):

  1. Load the current log file as a JSON array.
  2. Append the new record.
  3. If ``len(records) > max_records`` OR ``encoded_size > max_bytes``,
     rotate:
       * ``<base>.json``      → ``<base>.1.json``
       * ``<base>.1.json``    → ``<base>.2.json``
       * ... up to ``backup_count``
     The current file becomes the new ``<base>.json`` containing only the
     tail records that fit (typically a fresh empty array — or the last
     ``keep_after_rotate`` records if specified).
  4. Atomic write via :func:`secure_write_json` (which also chmods 0o600).

Defaults (configurable on the instance and via :class:`xtrade.config.Settings`):

    max_records       5000     records kept in the active file
    max_bytes         5 MB     raw size cap (post-serialization)
    backup_count      3        number of rotated archives kept
    keep_after_rotate 0        records carried into the new active file

Reading: :func:`load_log_with_history` returns every record from the
active file plus all rotated backups, ordered oldest → newest.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any, Optional

from xtrade.config import DEFAULTS
from xtrade.engineering.persistence import load_log
from xtrade.engineering.secure_io import secure_write_json


@dataclass(frozen=True)
class RotationPolicy:
    """Tunables for ``JSONLogRotator``. Defaults inherited from Settings."""
    max_records: int = 5000
    max_bytes: int = 5 * 1024 * 1024
    backup_count: int = 3
    keep_after_rotate: int = 0


def _default_policy() -> RotationPolicy:
    return RotationPolicy(
        max_records=DEFAULTS.log_max_records,
        max_bytes=DEFAULTS.log_max_bytes,
        backup_count=DEFAULTS.log_backup_count,
        keep_after_rotate=DEFAULTS.log_keep_after_rotate,
    )


def _backup_path(base_path: str, n: int) -> str:
    """Backup naming: my_log.json → my_log.1.json / my_log.2.json …

    Mirrors RotatingFileHandler's ``%d`` suffix convention, with the
    suffix inserted before the ``.json`` extension so file managers
    still show them as JSON.
    """
    root, ext = os.path.splitext(base_path)
    return f"{root}.{n}{ext or '.json'}"


def _needs_rotation(records: list, encoded_size: int,
                    policy: RotationPolicy) -> bool:
    if policy.max_records > 0 and len(records) > policy.max_records:
        return True
    if policy.max_bytes > 0 and encoded_size > policy.max_bytes:
        return True
    return False


def _shift_backups(base_path: str, policy: RotationPolicy) -> None:
    """Rotate <base>.N → <base>.(N+1), dropping the oldest beyond backup_count.

    Walks from highest existing backup down so we never clobber a target.
    """
    if policy.backup_count <= 0:
        return
    # Drop the oldest if it exists
    oldest = _backup_path(base_path, policy.backup_count)
    if os.path.exists(oldest):
        try:
            os.remove(oldest)
        except OSError:
            pass
    # Shift each existing N → N+1 from oldest to newest
    for n in range(policy.backup_count - 1, 0, -1):
        src = _backup_path(base_path, n)
        dst = _backup_path(base_path, n + 1)
        if os.path.exists(src):
            try:
                os.replace(src, dst)
            except OSError:
                pass


def rotate(base_path: str, *, policy: Optional[RotationPolicy] = None) -> dict:
    """Force a rotation regardless of size. Returns a report dict.

    Mostly useful for tests, admin tooling, and manual log archival.
    """
    pol = policy or _default_policy()
    if not os.path.exists(base_path):
        return {"rotated": False, "reason": "base file missing"}

    _shift_backups(base_path, pol)
    target_one = _backup_path(base_path, 1)

    # Move the current active file into slot 1, then write a fresh active
    # file. If keep_after_rotate > 0, carry the tail forward.
    try:
        records = load_log(base_path)
    except Exception:
        records = []
    try:
        os.replace(base_path, target_one)
    except OSError as exc:
        return {"rotated": False, "reason": f"rename failed: {exc}"}

    keep = records[-pol.keep_after_rotate:] if pol.keep_after_rotate > 0 else []
    secure_write_json(base_path, keep)
    return {
        "rotated": True,
        "moved_to": target_one,
        "carried_forward": len(keep),
        "archived_records": len(records),
    }


class JSONLogRotator:
    """Append-with-rotation for a single JSON-array log file.

    Use this for any log that grows unbounded over a long deployment
    (trade log, volume monitor, daemon log). Each ``append()`` is
    atomic + chmod-protected via :func:`secure_write_json`.
    """

    def __init__(self, path: str, *, policy: Optional[RotationPolicy] = None):
        self.path = path
        self.policy = policy or _default_policy()

    def append(self, record: Any) -> dict:
        """Append a record. Rotate if doing so would breach the policy.

        Returns a small report dict (``rotated`` flag + sizes). Failures
        in I/O are swallowed and reported via the return value rather
        than raised, so a transient FS hiccup never crashes the trading
        pipeline.
        """
        try:
            records = load_log(self.path)
        except Exception:
            records = []
        records.append(record)

        # Pre-write size check (cheap upper bound on what hits disk).
        try:
            encoded = json.dumps(records, indent=2)
            encoded_size = len(encoded)
        except (TypeError, ValueError):
            return {"appended": False, "rotated": False,
                    "reason": "record not JSON-serializable"}

        report = {"appended": True, "rotated": False,
                  "n_records": len(records), "encoded_size": encoded_size}

        if _needs_rotation(records, encoded_size, self.policy):
            # First persist the appended state (so the rotation archive
            # includes the new record), then rotate.
            if not secure_write_json(self.path, records):
                return {"appended": False, "rotated": False,
                        "reason": "write failed"}
            rot = rotate(self.path, policy=self.policy)
            report.update({"rotated": True, "rotation": rot})
        else:
            if not secure_write_json(self.path, records):
                return {"appended": False, "rotated": False,
                        "reason": "write failed"}

        return report


# ─── Convenience helpers ─────────────────────────────────────────────────────

def append_record(path: str, record: Any, *,
                   policy: Optional[RotationPolicy] = None) -> dict:
    """One-shot append-with-rotation. Stateless wrapper around
    :class:`JSONLogRotator` for callers that don't keep an instance."""
    return JSONLogRotator(path, policy=policy).append(record)


def load_log_with_history(path: str, *,
                            policy: Optional[RotationPolicy] = None) -> list:
    """Return every record across the active log + all rotated backups,
    ordered oldest → newest.

    Useful for end-of-month reports and Monte Carlo / metrics that want
    the full history beyond the current rotation window.
    """
    pol = policy or _default_policy()
    out: list = []
    # Backups in reverse order (highest N is oldest).
    for n in range(pol.backup_count, 0, -1):
        bp = _backup_path(path, n)
        if os.path.exists(bp):
            try:
                out.extend(load_log(bp))
            except Exception:
                pass
    if os.path.exists(path):
        try:
            out.extend(load_log(path))
        except Exception:
            pass
    return out


def cleanup_backups(path: str, *,
                     policy: Optional[RotationPolicy] = None) -> int:
    """Remove rotated backups beyond ``backup_count``. Returns count removed.

    Defensive — call once at startup to clean up after a previous version
    with a higher backup_count.
    """
    pol = policy or _default_policy()
    removed = 0
    n = pol.backup_count + 1
    while True:
        bp = _backup_path(path, n)
        if not os.path.exists(bp):
            break
        try:
            os.remove(bp)
            removed += 1
        except OSError:
            break
        n += 1
    return removed
