"""Time-of-day boards and daily distances use the rider's own clock, not UTC.

A 20:00 ride in California is 03:00 UTC the next day: it counted as a night ride and landed on
the next day's distance and streak. The trip's own zone (Trip.tz, an IANA name or an offset in
minutes) gives its local start, stored once as Trip.start_local.
"""
from datetime import datetime

import models
from database import backfill_start_local
from services import stats
from services.aggregator import Aggregator


def _trip(db, sid, uuid, start_utc, tz):
    if db.get(models.Rider, sid) is None:
        db.add(models.Rider(store_id=sid, display_name=sid, platform="google_play", flag="US"))
        db.commit()
    db.add(models.Trip(trip_uuid=uuid, rider_store_id=sid, validation_status="validated",
                       distance_km=12.0, duration_s=1800, start_utc=start_utc, end_utc=start_utc,
                       tz=tz))
    db.commit()
    backfill_start_local()
    db.expire_all()
    Aggregator(db).apply(db.get(models.Trip, uuid))


def _names(board):
    return {e["name"] for e in board}


def test_an_evening_ride_in_california_is_not_a_night_ride(db):
    _trip(db, "la-eve", "la-eve-1", datetime(2026, 6, 2, 3, 0), "America/Los_Angeles")  # 20:00
    assert "la-eve" not in _names(stats.night_rider(db))


def test_a_late_ride_in_california_is_a_night_ride(db):
    _trip(db, "la-late", "la-late-1", datetime(2026, 6, 2, 6, 30), "America/Los_Angeles")  # 23:30
    assert "la-late" in _names(stats.night_rider(db))


def test_an_offset_in_minutes_works_too(db):
    _trip(db, "off1", "off-1", datetime(2026, 6, 2, 3, 0), "-420")                          # 20:00
    t = db.get(models.Trip, "off-1")
    assert t.start_local == datetime(2026, 6, 1, 20, 0)


def test_the_daily_distance_lands_on_the_local_day(db):
    _trip(db, "la-day", "la-day-1", datetime(2026, 6, 2, 3, 0), "America/Los_Angeles")
    days = {d.date for d in db.query(models.DailyDistance).filter_by(store_id="la-day")}
    assert days == {datetime(2026, 6, 1).date()}
