"""Secure I/O — atomic JSON writes with strict file permissions.

Every state file the firm writes (trade log, kill-switch state, drawdown
state, daemon heartbeat) carries either operational state that gates new
orders or audit history that drives stats. A user who can edit those JSON
files directly bypasses every risk gate. This module centralizes:

1. **Atomic write** — write to ``<path>.tmp`` then ``os.replace`` so a
   crash mid-write never leaves a half-written file (which would
   corrupt ``load_log`` on the next read).

2. **Strict permissions** — ``os.chmod(path, 0o600)`` after write. On POSIX
   this restricts read/write to the file owner only; manual tampering
   from another user account is blocked at the OS level. On Windows the
   chmod is a no-op (Windows uses ACLs; ``os.chmod`` only flips read-only
   bit) — :func:`enforce_strict_permissions` still tries and reports the
   outcome via the return value so the caller can warn.

3. **Best-effort failure mode** — file I/O failures should NEVER crash the
   trading pipeline. Each helper returns a boolean to signal success;
   callers may log on False but should not raise.

Usage::

    from xtrade.engineering.secure_io import secure_write_json

    secure_write_json("kill_switch_state.json", {"tripped": True, ...})

    # or for in-place hardening:
    enforce_strict_permissions("winter_trade_log.json")
"""
from __future__ import annotations

import json
import os
import stat
import sys
from typing import Any, Optional


# Module-level default mode. 0o600 = rw-------  (owner read/write only).
SECURE_FILE_MODE = 0o600


def enforce_strict_permissions(path: str, *,
                                mode: int = SECURE_FILE_MODE) -> bool:
    """Apply strict permissions to ``path``.

    Returns True if the chmod succeeded; False on missing file, OS error,
    or Windows (where chmod can't enforce read-restrictions). The Windows
    case is intentionally treated as a soft failure: there's no Win32 API
    we can call without elevation, so we just report.
    """
    if not os.path.exists(path):
        return False
    if sys.platform == "win32":
        # Windows doesn't honor POSIX permission bits — chmod here only
        # flips the read-only attribute. Best-effort: still call it, but
        # report False so callers know the protection is NOT enforced.
        try:
            os.chmod(path, mode)
        except OSError:
            pass
        return False
    try:
        os.chmod(path, mode)
        return True
    except OSError:
        return False


def current_permissions(path: str) -> Optional[int]:
    """Return the file's current permission bits, or None if missing."""
    if not os.path.exists(path):
        return None
    try:
        return stat.S_IMODE(os.stat(path).st_mode)
    except OSError:
        return None


def secure_write_json(path: str, payload: Any, *,
                       mode: int = SECURE_FILE_MODE,
                       indent: int = 2) -> bool:
    """Atomic write of ``payload`` (JSON-serializable) to ``path`` with
    strict permissions applied.

    Steps:
        1. ``json.dumps`` first so a serialization error never leaves a
           half-empty file on disk.
        2. Write to ``<path>.tmp``, ``os.replace`` to atomic-swap.
        3. ``os.chmod(path, mode)`` to enforce 0o600 (POSIX).

    Returns True on success, False on any failure. Failures during the
    initial serialization step DO not write anything to disk.
    """
    try:
        serialized = json.dumps(payload, indent=indent)
    except (TypeError, ValueError):
        return False

    tmp_path = path + ".tmp"
    try:
        # Open with restrictive umask so the tmp file is created with
        # 0o600 from the start (otherwise umask 022 could create an
        # 0o644 tmp visible to other users between write and chmod).
        # On Windows os.open with O_CREAT respects mode but the OS may
        # not enforce it; the chmod after replace is the belt-and-braces.
        fd = os.open(tmp_path,
                     os.O_WRONLY | os.O_CREAT | os.O_TRUNC,
                     mode)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(serialized)
        except Exception:
            try:
                os.close(fd)
            except OSError:
                pass
            raise
        os.replace(tmp_path, path)
    except OSError:
        # Clean up the tmp on failure
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        return False

    # Re-apply chmod after replace (replace can reset mode on some FSes).
    enforce_strict_permissions(path, mode=mode)
    return True


def harden_default_state_files() -> dict:
    """Best-effort: apply 0o600 to every known state file in cwd.

    Returns a dict ``{path: ok_bool}`` describing what was hardened.
    Suitable to call once at dashboard startup so files created by
    previous (un-hardened) versions get retroactive protection.
    """
    # Lazy import — DEFAULTS may not have been fully constructed yet on
    # module load (circular import risk during package init).
    from xtrade.config import DEFAULTS

    candidates = [
        DEFAULTS.trade_log_file,
        DEFAULTS.paper_trade_log_file,
        DEFAULTS.kill_switch_state_file,
        DEFAULTS.dd_state_file,
        DEFAULTS.daemon_heartbeat_file,
        DEFAULTS.volume_monitor_log_file,
    ]
    return {path: enforce_strict_permissions(path) for path in candidates}
