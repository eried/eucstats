"""Smaller board and crew findings from the domain review, each reproduced before the fix."""
from datetime import date, datetime, timedelta

import models
from services import crews, stats


def _rider(db, sid, name=None):
    db.add(models.Rider(store_id=sid, display_name=name or sid, platform="google_play", flag="NO"))
    db.commit()
    db.add(models.Trip(trip_uuid=f"seed-{sid}", rider_store_id=sid, validation_status="validated",
                       distance_km=5.0, start_utc=models.utcnow() - timedelta(days=2),
                       end_utc=models.utcnow() - timedelta(days=2)))
    db.commit()


def test_the_week_across_new_year_is_one_week(db):
    # Mon 28 Dec 2026 to Sun 3 Jan 2027 is one ISO week; "%Y-%W" split it into two halves.
    _rider(db, "wk1", "Weeker")
    for i in range(7):
        db.add(models.DailyDistance(store_id="wk1", date=date(2026, 12, 28) + timedelta(days=i),
                                    km=10.0))
    db.commit()
    row = next(e for e in stats.week_leaderboard(db) if e["name"] == "Weeker")
    assert row["best_week_km"] == 70.0


def test_a_week_starts_on_monday(db):
    _rider(db, "wk2", "Weeker2")
    for d in (date(2026, 6, 7), date(2026, 6, 8)):        # a Sunday, then the Monday after
        db.add(models.DailyDistance(store_id="wk2", date=d, km=10.0))
    db.commit()
    row = next(e for e in stats.week_leaderboard(db) if e["name"] == "Weeker2")
    assert row["best_week_km"] == 10.0


def test_a_riders_position_comes_from_a_validated_ride(db):
    _rider(db, "loc1")
    db.add(models.Trip(trip_uuid="loc-ok", rider_store_id="loc1", validation_status="validated",
                       start_lat=59.9, start_lon=10.7, start_utc=datetime(2026, 6, 1)))
    db.add(models.Trip(trip_uuid="loc-bad", rider_store_id="loc1", validation_status="rejected",
                       start_lat=-33.9, start_lon=151.2, start_utc=datetime(2026, 6, 2)))
    db.commit()
    assert stats._rider_loc(db, "loc1") == (59.9, 10.7)
    from services import territory
    assert territory._last_starts(db, ["loc1"])["loc1"] == (59.9, 10.7)


def test_the_recap_counts_members_not_requests(db):
    from services import settings
    settings.set_crews(db, enabled=True, zoom=14, window_days=90, seed=2, cooldown_days=0,
                       max_members=0, opacity=0.55, creation_open=True)
    for sid in ("cnt-lead", "cnt-ask"):
        _rider(db, sid)
    c = crews.create(db, "cnt-lead", "Count Crew", "", join_policy="ask")
    before = crews.counts(db)["riders"]
    crews.join(db, "cnt-ask", c.clan_id)          # a request, not a member yet
    assert crews.counts(db)["riders"] == before


def test_the_last_rider_leaving_takes_the_crews_squares_with_it(db):
    from services import settings
    settings.set_crews(db, enabled=True, zoom=14, window_days=90, seed=2, cooldown_days=0,
                       max_members=0, opacity=0.55, creation_open=True)
    _rider(db, "fold1")
    c = crews.create(db, "fold1", "Fold Crew", "")
    db.add(models.ClanCell(tile="14/1/1", clan_id=c.clan_id, km=5.0, riders=1))
    db.commit()
    crews.leave(db, "fold1")
    assert db.query(models.ClanCell).filter_by(clan_id=c.clan_id).count() == 0
