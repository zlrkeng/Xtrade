"""Time-dependent session-status tests (Section 4).

Previously skipped (clock-dependent). Now covered with explicit
UTC datetimes via the ``_now_utc`` test seam.

Gold market session windows under test (UTC):

    Sydney    22-07
    Tokyo     00-09
    London    07-16
    NewYork   13-22

Overlaps the implementation should report:
    Sydney+Tokyo      hour 00-07
    Tokyo+London      hour 07-09
    London+NewYork    hour 13-16
    NewYork (alone)   hour 16-22
    Sydney (alone)    hour 22-23

time_status:
    Mon-Fri (any hour) → OPEN
    Sat                → CLOSED
    Sun (00-21)        → CLOSED
    Sun (22-23)        → PRE
"""
from __future__ import annotations

import sys
from datetime import UTC, datetime

from tests._helpers import TestRunner
from xtrade.portfolio.session import calc_session_status, calc_time_status


def utc(year=2026, month=6, day=4, hour=12, minute=0):
    """UTC datetime builder. June 1, 2026 is a Monday; offsets used below."""
    return datetime(year, month, day, hour, minute, tzinfo=UTC)


def main():
    r = TestRunner("session")

    # ─── calc_session_status: every meaningful hour bucket ──────────────────
    # All on a Wednesday (June 3, 2026) so weekday is irrelevant here.

    # 00:00 — Sydney + Tokyo overlap
    active, overlap, sess = calc_session_status(_now_utc=utc(day=3, hour=0))
    r.case("00:00 → Sydney+Tokyo active",
           condition=(active and overlap and "Sydney" in sess and "Tokyo" in sess))

    # 06:30 — Sydney + Tokyo (final overlap hour before London opens)
    active, overlap, sess = calc_session_status(_now_utc=utc(day=3, hour=6, minute=30))
    r.case("06:30 → Sydney+Tokyo still overlap",
           condition=(overlap and "Sydney" in sess and "Tokyo" in sess
                      and "London" not in sess))

    # 07:00 — Tokyo + London overlap (Sydney just closed at 07)
    active, overlap, sess = calc_session_status(_now_utc=utc(day=3, hour=7))
    r.case("07:00 → Tokyo+London overlap (Sydney closed)",
           condition=(overlap and "Tokyo" in sess and "London" in sess
                      and "Sydney" not in sess))

    # 09:00 — London alone (Tokyo just closed)
    active, overlap, sess = calc_session_status(_now_utc=utc(day=3, hour=9))
    r.case("09:00 → London alone (Tokyo closed)",
           condition=(active and not overlap and "London" in sess
                      and "Tokyo" not in sess and "NewYork" not in sess))

    # 13:00 — London + NewYork overlap (the high-liquidity kill-zone)
    active, overlap, sess = calc_session_status(_now_utc=utc(day=3, hour=13))
    r.case("13:00 → London+NewYork overlap",
           condition=(overlap and "London" in sess and "NewYork" in sess))

    # 15:00 — still London + NewYork
    active, overlap, sess = calc_session_status(_now_utc=utc(day=3, hour=15))
    r.case("15:00 → London+NewYork overlap",
           condition=(overlap and "London" in sess and "NewYork" in sess))

    # 16:00 — NewYork alone (London just closed)
    active, overlap, sess = calc_session_status(_now_utc=utc(day=3, hour=16))
    r.case("16:00 → NewYork alone (London closed)",
           condition=(active and not overlap and "NewYork" in sess
                      and "London" not in sess))

    # 21:30 — still NewYork alone
    active, overlap, sess = calc_session_status(_now_utc=utc(day=3, hour=21, minute=30))
    r.case("21:30 → NewYork alone",
           condition=(active and not overlap and sess == "NewYork"))

    # 22:00 — Sydney opens, NewYork just closed (boundary)
    active, overlap, sess = calc_session_status(_now_utc=utc(day=3, hour=22))
    r.case("22:00 → Sydney alone (NewYork closed)",
           condition=(active and not overlap and sess == "Sydney"))

    # 23:30 — Sydney alone, late
    active, overlap, sess = calc_session_status(_now_utc=utc(day=3, hour=23, minute=30))
    r.case("23:30 → Sydney alone",
           condition=(active and not overlap and sess == "Sydney"))

    # active flag at every hour of a weekday → never OFF on weekdays here
    # because at least one session is open every hour. Verify exhaustively.
    bad_hour = None
    for h in range(24):
        active, _, sess = calc_session_status(_now_utc=utc(day=3, hour=h))
        if not active or sess == "OFF":
            bad_hour = h
            break
    r.case("session is active every hour of a weekday",
           condition=bad_hour is None)

    # ─── calc_time_status: every weekday + weekend boundary ────────────────
    # June 1, 2026 = Monday; … June 7 = Sunday
    for day, name, expected in [
        (1, "Mon", "OPEN"), (2, "Tue", "OPEN"), (3, "Wed", "OPEN"),
        (4, "Thu", "OPEN"), (5, "Fri", "OPEN"),
    ]:
        status = calc_time_status(_now_utc=utc(day=day, hour=10))
        r.case(f"{name} 10:00 → {expected}", got=status, expected=expected)

    # Saturday at every test hour → CLOSED
    for h in (0, 9, 12, 18, 22, 23):
        status = calc_time_status(_now_utc=utc(day=6, hour=h))
        r.case(f"Sat {h:02d}:00 → CLOSED",
               got=status, expected="CLOSED")

    # Sunday 00-21 → CLOSED
    for h in (0, 9, 18, 21):
        status = calc_time_status(_now_utc=utc(day=7, hour=h))
        r.case(f"Sun {h:02d}:00 → CLOSED",
               got=status, expected="CLOSED")

    # Sunday 22-23 → PRE
    for h in (22, 23):
        status = calc_time_status(_now_utc=utc(day=7, hour=h))
        r.case(f"Sun {h:02d}:00 → PRE (Asia open imminent)",
               got=status, expected="PRE")

    # Monday 00:00 (immediately after the PRE window) → OPEN
    status = calc_time_status(_now_utc=utc(day=8, hour=0))
    r.case("Mon 00:00 → OPEN",
           got=status, expected="OPEN")

    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
