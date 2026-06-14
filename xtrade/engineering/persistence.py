"""Trade-log persistence.

Atomic-write JSON append for the firm's trade log. Replaces v26 lines
2993-3028. The hard-coded global TRADE_LOG_FILE is replaced by a
`trade_log_file` kwarg that falls back to `xtrade.config.DEFAULTS.trade_log_file`.

Section 3 (Security)
--------------------
Writes route through :func:`xtrade.engineering.secure_io.secure_write_json`
which performs an atomic ``tmp → replace`` swap AND enforces ``0o600``
permissions on the resulting file. The integrity of the trade log gates
every realized-PnL kill switch decision; a tampered log would silently
bypass the firm's daily-loss limit.

Section 4 (Log Rotation)
------------------------
The legacy implementation truncated to the last 500 records (``logs[-500:]``)
which silently DROPPED history beyond that window — Monte Carlo and the
per-strategy stats had nothing older to use. ``save_trade_log`` now routes
through :class:`xtrade.engineering.log_rotation.JSONLogRotator` which keeps
the last ``log_max_records`` (default 5000) in the active file and rotates
older history into numbered backups so :func:`load_log_with_history` can
reconstruct the full timeline when needed.
"""
from __future__ import annotations

import json
import os
from datetime import datetime

from xtrade.config import DEFAULTS


def load_log(log_file):
    if os.path.exists(log_file):
        try:
            with open(log_file) as f:
                c = f.read().strip()
                return json.loads(c) if c else []
        except json.JSONDecodeError:
            if os.path.exists(log_file):
                backup = log_file + ".bak." + datetime.now().strftime("%Y%m%d%H%M%S")
                try:
                    os.rename(log_file, backup)
                except Exception:
                    pass
            return []
        except Exception:
            return []
    return []


def save_trade_log(record, trade_log_file=None):
    """Atomic write with strict permissions (0o600 on POSIX) + rotation.

    Delegates to the JSON log rotator, which:
      1. Appends ``record`` to the existing log.
      2. Writes via ``secure_write_json`` (atomic + chmod 0o600).
      3. Rotates to ``<file>.1.json`` / ``.2.json`` / ``.3.json`` once the
         active file exceeds ``log_max_records`` or ``log_max_bytes``.

    No history is lost — use :func:`xtrade.engineering.log_rotation.load_log_with_history`
    to read the active log + all archived backups.
    """
    # Lazy import so log_rotation can import persistence.load_log without
    # circular-import drama.
    from xtrade.engineering.log_rotation import append_record

    trade_log_file = trade_log_file or DEFAULTS.trade_log_file
    append_record(trade_log_file, record)
