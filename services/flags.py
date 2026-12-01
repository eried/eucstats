"""Flagged trips that nobody reviewed are settled after three months.

A flagged trip waits for an admin. When none comes, the rider sees "under review" for good and
the app keeps asking about it: four such trips were asked about some 500 times each in one week.
After REVIEW_DAYS without a decision, the trip is rejected. That changes nothing on the boards,
because a flagged trip was never counted, and the app's next look gives it a final answer.

The flag reasons are kept, so the reason stays readable in the admin.
"""
from __future__ import annotations

from datetime import timedelta

from models import Trip, utcnow

REVIEW_DAYS = 90


def settle_stale_flags(db, now=None, days: int = REVIEW_DAYS) -> int:
    """Reject flagged trips uploaded more than `days` ago. Returns how many."""
    cutoff = (now or utcnow()) - timedelta(days=days)
    rows = (db.query(Trip)
            .filter(Trip.validation_status == "flagged", Trip.created_at < cutoff)
            .all())
    for t in rows:
        t.validation_status = "rejected"
    if rows:
        db.commit()
    return len(rows)
