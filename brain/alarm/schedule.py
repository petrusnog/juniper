"""When an alarm fires next (ADR-040): the recurrence the device schedules, computed here too so
the brain knows which occurrence a pack belongs to."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any


def next_fire(alarm: dict[str, Any], now: datetime) -> datetime | None:
    """The next moment ``alarm`` fires after ``now`` (``now`` carries the timezone), or ``None``
    when it is off. ``days`` is Monday = 0; empty means the next time the clock reads ``time``."""
    if not alarm.get("enabled", True):
        return None
    hour, minute = (int(part) for part in str(alarm["time"]).split(":"))
    days = set(alarm.get("days") or [])
    for offset in range(0, 8):
        day = (now + timedelta(days=offset)).replace(
            hour=hour, minute=minute, second=0, microsecond=0
        )
        if day <= now:
            continue
        if not days or day.weekday() in days:
            return day
    return None
