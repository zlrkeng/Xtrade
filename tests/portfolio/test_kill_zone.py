"""Tests for the kill-zone (London/NY overlap) session filter."""
from __future__ import annotations

import sys

from tests._helpers import TestRunner
from xtrade.portfolio.compliance import (
    ComplianceRules, check_compliance, in_kill_zone, kill_zone_only,
)
from datetime import UTC, datetime


def _at(h: int) -> datetime:
    return datetime(2024, 6, 5, h, 30, tzinfo=UTC)  # Wed (allowed weekday)


def main() -> int:
    r = TestRunner("kill_zone")

    # ── in_kill_zone pure helper ────────────────────────────────────────
    r.case("11 UTC outside kill zone", got=in_kill_zone(11), expected=False)
    r.case("12 UTC inside kill zone",  got=in_kill_zone(12), expected=True)
    r.case("15 UTC inside kill zone",  got=in_kill_zone(15), expected=True)
    r.case("16 UTC outside (end exclusive)",
           got=in_kill_zone(16), expected=False)
    r.case("3 UTC (Asia) outside",     got=in_kill_zone(3),  expected=False)

    # Custom window
    r.case("custom 7-22 includes 20",
           got=in_kill_zone(20, start=7, end=22), expected=True)

    # ── kill_zone_only preset via ComplianceRules ───────────────────────
    rules = kill_zone_only()
    v = check_compliance("GOLDm#", rules=rules, _now_utc=_at(13))
    r.case("13:30 UTC inside kill zone allowed",
           condition=(v.allow and v.rule == "ok"))

    v = check_compliance("GOLDm#", rules=rules, _now_utc=_at(3))
    r.case("03:30 UTC outside kill zone blocked",
           condition=(not v.allow and v.rule == "hours"))

    v = check_compliance("GOLDm#", rules=rules, _now_utc=_at(11))
    r.case("11:30 UTC outside kill zone blocked",
           condition=(not v.allow and v.rule == "hours"))

    v = check_compliance("GOLDm#", rules=rules, _now_utc=_at(15))
    r.case("15:30 UTC inside kill zone allowed",
           condition=(v.allow))

    # Default (permissive) rules let everything through
    v = check_compliance("GOLDm#", rules=ComplianceRules(), _now_utc=_at(3))
    r.case("default rules allow any hour",
           condition=(v.allow))

    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
