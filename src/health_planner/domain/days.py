"""The diet day (I11, R1.10): a local date that ends at a configured cutoff, not at midnight."""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo


def diet_day(at: datetime, time_zone: ZoneInfo, cutoff: time) -> date:
    """The diet day a moment belongs to. Before the cutoff, it is still the previous day."""
    if at.tzinfo is None:
        raise ValueError("a moment must carry its time zone")
    local = at.astimezone(time_zone)
    return local.date() - timedelta(days=1) if local.time() < cutoff else local.date()
