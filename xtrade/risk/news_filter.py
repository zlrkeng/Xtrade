"""Risk team — high-impact news blackout.

Hard-coded fixed schedule (UTC) of recurring economic releases (NFP, CPI,
FOMC, Jobless Claims, GDP, PPI). Returns DANGER / CAUTION / CLEAR plus a
message and the matched event name. ±30 min = DANGER, ±2 hr = CAUTION.

Test seam (Section 4): pass ``_now_utc=datetime(...)`` to pin the clock.
Mirrors the convention already used by :func:`xtrade.risk.kill_switch.check_kill_switch`.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Optional


def check_news_filter(_now_utc: Optional[datetime] = None):
    """Return (status, message, next_event) for high-impact news proximity.

    Parameters
    ----------
    _now_utc : datetime, optional
        Override the clock. Defaults to ``datetime.now(UTC)``. Used by
        tests to pin every weekday × hour × minute combination without
        needing a 3rd-party time-freeze library.
    """
    now = _now_utc if _now_utc is not None else datetime.now(UTC)
    weekday = now.weekday()  # 0 = Mon
    hour = now.hour
    minute = now.minute
    day = now.day
    now_min = hour * 60 + minute

    events = []

    if weekday == 3:
        events.append(("Jobless Claims", 12 * 60 + 30))

    if weekday == 4 and day <= 7:
        events.append(("NFP (Non-Farm Payrolls)", 12 * 60 + 30))

    if 10 <= day <= 14 and weekday < 5:
        events.append(("CPI (possible)", 12 * 60 + 30))

    if weekday == 2 and 13 <= day <= 22:
        events.append(("FOMC (possible)", 18 * 60))

    month = now.month
    if month in [3, 6, 9, 12] and 25 <= day <= 30:
        events.append(("GDP (possible)", 12 * 60 + 30))

    if 12 <= day <= 16 and weekday < 5:
        events.append(("PPI (possible)", 12 * 60 + 30))

    status = "CLEAR"
    message = "No major news nearby"
    next_event = ""

    for event_name, event_min in events:
        diff = abs(now_min - event_min)
        if diff <= 30:
            status = "DANGER"
            message = f"⛔ {event_name} ±30min — STOP NEW ORDERS"
            next_event = event_name
            break
        elif diff <= 120:
            if status != "DANGER":
                status = "CAUTION"
                hrs = diff // 60
                mins = diff % 60
                direction = "in" if now_min < event_min else "ago"
                message = f"⚠️ {event_name} {hrs}h{mins}m {direction} — REDUCE SIZE"
                next_event = event_name

    return status, message, next_event
