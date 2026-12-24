"""The rider's own clock for a trip.

Boards such as night rider, early bird, weekend and commuter, and the daily distance behind
streaks, are about the rider's day. Trips are stored in UTC, so a 20:00 ride in California
read as 03:00 the next day. Each trip carries its zone (an IANA name, or the offset in minutes
the app sent when it had no name), and this turns its UTC start into local wall-clock time.
"""
from __future__ import annotations

from datetime import datetime, timezone


def local_start(start_utc: datetime | None, tz_value) -> datetime | None:
    """Naive local wall-clock time of a naive-UTC start, or None. Unknown zones fall back to UTC."""
    if start_utc is None:
        return None
    from services.telegram import _trip_zone
    zone = _trip_zone(tz_value, "UTC")
    return start_utc.replace(tzinfo=timezone.utc).astimezone(zone).replace(tzinfo=None)
