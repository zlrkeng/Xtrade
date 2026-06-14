"""Portfolio team — compliance gate (Stage 7+ gap fill).

Validates that an intended new order satisfies the firm's operational rules
BEFORE it reaches the broker. Runs as a precondition inside
`engineering.execution.execute_trade` alongside the kill switch and exposure
cap; also reusable directly from the pipeline / backtester.

Rule set:

  1. Instrument whitelist  — if set, only listed symbols are allowed.
  2. Instrument blacklist  — these symbols are always rejected, even if
                              whitelisted (deny takes precedence).
  3. Trading hours (UTC)   — list of (start, end) windows in UTC hours.
                              None means no time restriction.
                              ``end == start`` is treated as 24h (always open).
                              ``end < start`` wraps midnight (e.g. (22, 7)).
  4. Allowed weekdays      — set of weekday ints (0=Mon … 6=Sun).
                              Default {0,1,2,3,4} (Mon-Fri).
  5. Max trades per UTC day — circuit breaker counting entries in the trade
                              log dated today.

Each rule that fires returns a ``ComplianceVerdict`` with allow=False and a
short reason. The first violation wins; subsequent rules aren't evaluated.

Settings carry a `compliance_rules_file` path so the dashboard / daemon can
load a project-specific rule set from JSON without code changes.
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Optional

from xtrade.config import DEFAULTS
from xtrade.engineering.persistence import load_log


@dataclass
class ComplianceRules:
    """Configurable rule set. Defaults are intentionally permissive so the
    module is opt-in: importing it changes nothing until rules are tightened.
    """
    instrument_whitelist: Optional[set[str]] = None     # None = allow all
    instrument_blacklist: set[str] = field(default_factory=set)
    allowed_hours_utc: Optional[list] = None             # list of (start_h, end_h) tuples
    allowed_weekdays: set[int] = field(default_factory=lambda: {0, 1, 2, 3, 4})
    max_trades_per_day: Optional[int] = None
    blacklist_reasons: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        d = asdict(self)
        # JSON can't carry sets; convert to sorted lists
        if d.get("instrument_whitelist") is not None:
            d["instrument_whitelist"] = sorted(d["instrument_whitelist"])
        d["instrument_blacklist"] = sorted(d["instrument_blacklist"])
        d["allowed_weekdays"] = sorted(d["allowed_weekdays"])
        if d.get("allowed_hours_utc"):
            d["allowed_hours_utc"] = [list(t) for t in d["allowed_hours_utc"]]
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "ComplianceRules":
        d = dict(d)
        if d.get("instrument_whitelist") is not None:
            d["instrument_whitelist"] = set(d["instrument_whitelist"])
        if d.get("instrument_blacklist") is not None:
            d["instrument_blacklist"] = set(d["instrument_blacklist"])
        if d.get("allowed_weekdays") is not None:
            d["allowed_weekdays"] = set(d["allowed_weekdays"])
        if d.get("allowed_hours_utc"):
            d["allowed_hours_utc"] = [tuple(t) for t in d["allowed_hours_utc"]]
        return cls(**d)


@dataclass
class ComplianceVerdict:
    """Result of a check. allow=True means proceed; allow=False blocks."""
    allow: bool
    reason: str
    rule: str   # which rule fired: 'whitelist' / 'blacklist' / 'hours' / 'weekday' / 'max_trades' / 'ok'


# Module-level default rules (permissive). Replace in-place to enforce
# project-wide policy without re-importing.
DEFAULT_RULES = ComplianceRules()


def _in_window(hour: int, start: int, end: int) -> bool:
    """Is `hour` within the [start, end) UTC window? Wraps midnight if end < start."""
    if start == end:
        return True
    if start < end:
        return start <= hour < end
    # wraps midnight (e.g. (22, 7))
    return hour >= start or hour < end


def check_compliance(symbol: str,
                      *,
                      rules: Optional[ComplianceRules] = None,
                      trade_log_file: Optional[str] = None,
                      _now_utc: Optional[datetime] = None,
                      ) -> ComplianceVerdict:
    """Validate that placing an order on `symbol` right now is compliant.

    `_now_utc` is a test seam (defaults to datetime.now(UTC)).
    `trade_log_file` is used only by the max_trades_per_day rule.
    """
    rules = rules or DEFAULT_RULES
    now = _now_utc or datetime.now(UTC)

    # 1. Blacklist (highest priority — deny wins)
    if symbol in rules.instrument_blacklist:
        reason = rules.blacklist_reasons.get(symbol, f"{symbol!r} is on the instrument blacklist")
        return ComplianceVerdict(False, reason, "blacklist")

    # 2. Whitelist (if defined)
    if rules.instrument_whitelist is not None and symbol not in rules.instrument_whitelist:
        return ComplianceVerdict(
            False,
            f"{symbol!r} not in whitelist {sorted(rules.instrument_whitelist)}",
            "whitelist",
        )

    # 3. Weekday
    if now.weekday() not in rules.allowed_weekdays:
        weekday_names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
        return ComplianceVerdict(
            False,
            f"{weekday_names[now.weekday()]} is not an allowed trading day "
            f"(allowed: {sorted(weekday_names[w] for w in rules.allowed_weekdays)})",
            "weekday",
        )

    # 4. Trading hours
    if rules.allowed_hours_utc:
        hour = now.hour
        if not any(_in_window(hour, s, e) for s, e in rules.allowed_hours_utc):
            return ComplianceVerdict(
                False,
                f"current hour {hour}:00 UTC is outside allowed windows "
                f"{rules.allowed_hours_utc}",
                "hours",
            )

    # 5. Max trades per UTC day
    if rules.max_trades_per_day is not None and rules.max_trades_per_day >= 0:
        log_path = trade_log_file or DEFAULTS.trade_log_file
        try:
            logs = load_log(log_path)
        except Exception:
            logs = []
        today = now.date().isoformat()
        # Count OPEN entries (records with 'ticket' and a 'ts' that starts today).
        # Close-records duplicate the ticket so we'd double-count; use ts not ts_close.
        trades_today = 0
        for t in logs:
            ts = t.get("ts", "")
            if ts.startswith(today) and "profit" not in t:
                trades_today += 1
        if trades_today >= rules.max_trades_per_day:
            return ComplianceVerdict(
                False,
                f"max trades per day reached: {trades_today}/{rules.max_trades_per_day} on {today}",
                "max_trades",
            )

    return ComplianceVerdict(True, "OK", "ok")


# ─── Preset factories ────────────────────────────────────────────────────────

def london_ny_hours() -> ComplianceRules:
    """London + NY only (07:00–22:00 UTC). Useful for gold / forex majors."""
    return ComplianceRules(allowed_hours_utc=[(7, 22)])


def london_only() -> ComplianceRules:
    """London session only (07:00–16:00 UTC)."""
    return ComplianceRules(allowed_hours_utc=[(7, 16)])


def ny_only() -> ComplianceRules:
    """NY session only (13:00–22:00 UTC)."""
    return ComplianceRules(allowed_hours_utc=[(13, 22)])


def kill_zone_only() -> ComplianceRules:
    """London/NY OVERLAP only — the institutional kill zone.

    Window is 12:00-16:00 UTC inclusive of the prime overlap when
    XAUUSD prints its directional moves. Outside this window the early
    Asian / late-NY tape is choppy and stops you out for nothing.
    """
    return ComplianceRules(allowed_hours_utc=[(12, 16)])


def in_kill_zone(hour_utc: int, *, start: int = 12, end: int = 16) -> bool:
    """Pure helper for backtests: is the given UTC hour inside the kill zone?

    Bar-based callers can pass ``pd.Timestamp(...).hour`` from each H4
    candle and decide without instantiating the full ComplianceRules
    machinery. Wraps midnight if ``end < start``.
    """
    return _in_window(int(hour_utc), int(start), int(end))


def gold_only(*, also_xauusd: bool = True) -> ComplianceRules:
    """Whitelist gold instruments only.

    `also_xauusd=True` accepts the canonical XAUUSD alongside the broker's
    GOLDm# / GOLD# variants.
    """
    allowed = {"GOLDm#", "GOLD#", "GOLD", "XAUm"}
    if also_xauusd:
        allowed.add("XAUUSD")
    return ComplianceRules(instrument_whitelist=allowed)


def forex_majors_only() -> ComplianceRules:
    """Whitelist the 7 major forex pairs."""
    majors = {"EURUSD", "USDJPY", "GBPUSD", "AUDUSD", "USDCHF", "USDCAD", "NZDUSD"}
    return ComplianceRules(instrument_whitelist=majors)


def conservative_default(symbol: str = "GOLDm#",
                         max_trades_per_day: int = 5) -> ComplianceRules:
    """Sensible production defaults: London-NY hours, Mon-Fri, capped trade count,
    and whitelist the given symbol.
    """
    return ComplianceRules(
        instrument_whitelist={symbol, "XAUUSD"},
        allowed_hours_utc=[(7, 22)],
        allowed_weekdays={0, 1, 2, 3, 4},
        max_trades_per_day=max_trades_per_day,
    )


# ─── Rules-file I/O ──────────────────────────────────────────────────────────

def load_rules(path: str) -> ComplianceRules:
    """Load rules from a JSON file. Missing file -> permissive defaults."""
    if not os.path.exists(path):
        return ComplianceRules()
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return ComplianceRules.from_dict(data)
    except Exception:
        return ComplianceRules()


def save_rules(rules: ComplianceRules, path: str) -> None:
    """Write rules to a JSON file."""
    with open(path, "w", encoding="utf-8") as f:
        json.dump(rules.to_dict(), f, indent=2)
