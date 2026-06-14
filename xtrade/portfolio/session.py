"""Portfolio team — trading-session detection.

Gold market sessions in UTC: Sydney 22-07, Tokyo 00-09, London 07-16, NY 13-22.
Session overlaps (London/NY) signal higher liquidity and are reported separately.
Time-status distinguishes weekend (CLOSED) from pre-Asia open (PRE) from active (OPEN).

Test seam (Section 4): pass ``_now_utc=datetime(...)`` to pin the clock.
Mirrors the convention used by :func:`xtrade.risk.kill_switch.check_kill_switch`
and :func:`xtrade.risk.news_filter.check_news_filter`.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Optional


def calc_session_status(_now_utc: Optional[datetime] = None):
    """Return ``(active, overlap, sess_str)`` for the current UTC moment.

    Parameters
    ----------
    _now_utc : datetime, optional
        Override the clock (UTC-aware). Defaults to ``datetime.now(UTC)``.
    """
    now_utc = _now_utc if _now_utc is not None else datetime.now(UTC)
    h = now_utc.hour
    sessions = []
    if 22 <= h or h < 7:
        sessions.append("Sydney")
    if 0 <= h < 9:
        sessions.append("Tokyo")
    if 7 <= h < 16:
        sessions.append("London")
    if 13 <= h < 22:
        sessions.append("NewYork")
    active = len(sessions) > 0
    overlap = len(sessions) >= 2
    sess_str = "/".join(sessions) if sessions else "OFF"
    return active, overlap, sess_str


def calc_time_status(_now_utc: Optional[datetime] = None):
    """Return ``'OPEN'`` / ``'CLOSED'`` / ``'PRE'`` for the current weekday/hour.

    Parameters
    ----------
    _now_utc : datetime, optional
        Override the clock (UTC-aware). Defaults to ``datetime.now(UTC)``.
    """
    now_utc = _now_utc if _now_utc is not None else datetime.now(UTC)
    weekday = now_utc.weekday()  # 0 = Mon, 6 = Sun
    h = now_utc.hour
    if weekday >= 5:  # Sat-Sun
        if weekday == 6 and h >= 22:
            return "PRE"
        return "CLOSED"
    return "OPEN"
