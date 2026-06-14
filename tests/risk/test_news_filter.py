"""Time-dependent news_filter tests (Section 4).

Previously skipped (clock-dependent). Now covered with explicit
UTC datetimes via the ``_now_utc`` test seam.

Schedule under test (UTC, all hard-coded in news_filter.py):

    Jobless Claims    Thursday          12:30
    NFP               1st Fri of month  12:30
    CPI               days 10-14 wkday  12:30
    FOMC              Wed, days 13-22   18:00
    GDP               Mar/Jun/Sep/Dec   12:30  on days 25-30
    PPI               days 12-16 wkday  12:30

Each event:  ±30 min → DANGER, ±2 hr → CAUTION, else CLEAR.
"""
from __future__ import annotations

import sys
from datetime import UTC, datetime

from tests._helpers import TestRunner
from xtrade.risk.news_filter import check_news_filter


def at(year=2026, month=6, day=4, hour=12, minute=30):
    """Convenience UTC datetime builder for test fixtures."""
    return datetime(year, month, day, hour, minute, tzinfo=UTC)


def main():
    r = TestRunner("news_filter")

    # ─── CLEAR: random Tuesday at 04:00 (no event nearby) ────────────────────
    t = datetime(2026, 6, 2, 4, 0, tzinfo=UTC)  # Tue, day 2, 04:00
    status, msg, evt = check_news_filter(_now_utc=t)
    r.case("clean window → CLEAR",
           got=status, expected="CLEAR")
    r.case("CLEAR message",
           condition="No major news" in msg)

    # ─── Jobless Claims: Thursday 12:30 ─────────────────────────────────────
    t = datetime(2026, 6, 4, 12, 30, tzinfo=UTC)  # Thursday
    status, _, evt = check_news_filter(_now_utc=t)
    r.case("Thu 12:30 (Jobless Claims, ±0) → DANGER",
           got=status, expected="DANGER")
    r.case("Jobless Claims event echoed",
           condition="Jobless" in evt)

    # Thursday 12:00 — 30 min before, still DANGER (boundary inclusive)
    t = datetime(2026, 6, 4, 12, 0, tzinfo=UTC)
    status, _, _ = check_news_filter(_now_utc=t)
    r.case("Thu 12:00 (30 min before Jobless) → DANGER (boundary)",
           got=status, expected="DANGER")

    # Thursday 11:00 — 90 min before → CAUTION
    t = datetime(2026, 6, 4, 11, 0, tzinfo=UTC)
    status, _, _ = check_news_filter(_now_utc=t)
    r.case("Thu 11:00 (90 min before Jobless) → CAUTION",
           got=status, expected="CAUTION")

    # Thursday 09:00 — 3.5 hr before → CLEAR
    t = datetime(2026, 6, 4, 9, 0, tzinfo=UTC)
    status, _, _ = check_news_filter(_now_utc=t)
    r.case("Thu 09:00 (3.5 hr before) → CLEAR",
           got=status, expected="CLEAR")

    # ─── NFP: 1st Friday of the month at 12:30 ──────────────────────────────
    # June 2026: 1st = Mon, so 1st Friday = June 5
    t = datetime(2026, 6, 5, 12, 30, tzinfo=UTC)
    status, _, evt = check_news_filter(_now_utc=t)
    r.case("1st Fri 12:30 → DANGER",
           got=status, expected="DANGER")
    r.case("NFP event echoed",
           condition="NFP" in evt)

    # Second Friday: June 12 — NFP doesn't fire (only first Friday). day=12
    # falls in BOTH the CPI window (10-14) and the PPI window (12-16). CPI is
    # appended first, so it is the event the loop reports.
    t = datetime(2026, 6, 12, 12, 30, tzinfo=UTC)
    status, _, evt = check_news_filter(_now_utc=t)
    r.case("Fri Jun 12 12:30 → DANGER (CPI+PPI overlap)",
           got=status, expected="DANGER")
    r.case("overlap window reports CPI (checked before PPI)",
           condition="CPI" in evt)

    # June 15 (Mon) is in the PPI window (12-16) but NOT the CPI window
    # (10-14) → a clean PPI-only assertion.
    t = datetime(2026, 6, 15, 12, 30, tzinfo=UTC)
    status, _, evt = check_news_filter(_now_utc=t)
    r.case("Mon Jun 15 12:30 → DANGER (PPI-only window)",
           got=status, expected="DANGER")
    r.case("PPI event echoed on a PPI-only date",
           condition="PPI" in evt)

    # Second Friday at 06:00 — outside all event windows → CLEAR
    t = datetime(2026, 6, 12, 6, 0, tzinfo=UTC)
    status, _, _ = check_news_filter(_now_utc=t)
    r.case("Fri Jun 12 06:00 → CLEAR (outside windows)",
           got=status, expected="CLEAR")

    # ─── CPI: day 10-14 weekday at 12:30 ────────────────────────────────────
    # June 10, 2026 = Wednesday → CPI possible
    t = datetime(2026, 6, 10, 12, 30, tzinfo=UTC)
    status, _, evt = check_news_filter(_now_utc=t)
    r.case("Wed Jun 10 12:30 → DANGER (CPI window)",
           got=status, expected="DANGER")
    r.case("CPI event echoed",
           condition="CPI" in evt)

    # ─── FOMC: Wednesday days 13-22 at 18:00 ────────────────────────────────
    # June 17, 2026 = Wednesday, day 17 → FOMC
    t = datetime(2026, 6, 17, 18, 0, tzinfo=UTC)
    status, _, evt = check_news_filter(_now_utc=t)
    r.case("Wed Jun 17 18:00 → DANGER (FOMC)",
           got=status, expected="DANGER")
    r.case("FOMC event echoed",
           condition="FOMC" in evt)

    # FOMC at 16:00 — 2hr before → CAUTION (boundary)
    t = datetime(2026, 6, 17, 16, 0, tzinfo=UTC)
    status, _, _ = check_news_filter(_now_utc=t)
    r.case("Wed Jun 17 16:00 (2hr before FOMC) → CAUTION (boundary)",
           got=status, expected="CAUTION")

    # ─── GDP: Mar/Jun/Sep/Dec, day 25-30 at 12:30 ──────────────────────────
    # June 26, 2026 = Friday, day 26
    t = datetime(2026, 6, 26, 12, 30, tzinfo=UTC)
    status, _, evt = check_news_filter(_now_utc=t)
    r.case("Fri Jun 26 12:30 → DANGER (GDP window)",
           got=status, expected="DANGER")
    r.case("GDP event echoed",
           condition="GDP" in evt)

    # ─── PPI vs CPI overlap (day 12-14 = both possible) ─────────────────────
    # June 12 is Fri (in both PPI 12-16 and CPI 10-14 windows). The function
    # picks the first matching event encountered; both produce DANGER at 12:30.
    t = datetime(2026, 6, 12, 12, 30, tzinfo=UTC)
    status, _, _ = check_news_filter(_now_utc=t)
    r.case("PPI/CPI overlap window at 12:30 → DANGER",
           got=status, expected="DANGER")

    # ─── DANGER takes precedence over CAUTION ───────────────────────────────
    # On a Thursday in the CPI window, 12:30 → DANGER (jobless) even if
    # CPI (also DANGER) and PPI (CAUTION at ±2hr) would race. June 11 = Thu,
    # day 11 → in CPI window (10-14) AND Jobless Thursday.
    t = datetime(2026, 6, 11, 12, 30, tzinfo=UTC)
    status, _, _ = check_news_filter(_now_utc=t)
    r.case("multi-event window at 12:30 → still DANGER",
           got=status, expected="DANGER")

    # ─── Weekend: no events (events only fire on their scheduled weekdays) ─
    t = datetime(2026, 6, 6, 12, 30, tzinfo=UTC)  # Saturday
    status, _, _ = check_news_filter(_now_utc=t)
    r.case("Saturday 12:30 → CLEAR (no events scheduled)",
           got=status, expected="CLEAR")

    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
