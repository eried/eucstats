"""Two rebuild bugs a domain review found, each reproduced before the fix.

* A zoom change: the previous holders were read whatever their zoom, so old z14 squares were
  pinned as incumbents and written back as z13 coordinates, far from where anybody rode.
* Recency: "when this crew last rode this square" started at 0.0 and took the max against a
  negative age, so it was 0.0 for every square, and every square read as won just now.
"""
import models
from services import territory
from test_territory_rebuild import _block, _crew, _ride, _settings

Z = 14


def test_a_zoom_change_leaves_no_squares_from_the_old_zoom(db):
    _settings(db)
    c = _crew(db, "zoomer", "Zoom Crew")
    _ride(db, "zoomer", c.clan_id, "zm-1", _block(4), km=60.0, days_ago=2)
    territory.rebuild(db, window_days=90, zoom=Z, seed=2)
    assert db.query(models.ClanCell).count() > 0, "nothing held at z14, so this proves nothing"

    territory.rebuild(db, window_days=90, zoom=13, seed=2)
    tiles = [r.tile for r in db.query(models.ClanCell).all()]
    assert tiles and all(t.startswith("13/") for t in tiles), tiles
    # and only where the riding is: every square is one the ride actually crossed at z13
    acc, _ = territory.accumulate(db, 90, 13)
    assert set(tiles) <= set(acc), sorted(set(tiles) - set(acc))


def test_recency_remembers_how_long_ago_a_square_was_ridden(db):
    _settings(db)
    c = _crew(db, "oldie", "Old Ride Crew")
    _ride(db, "oldie", c.clan_id, "old-1", _block(3), km=60.0, days_ago=20)
    _, recency = territory.accumulate(db, 90, Z)
    mine = [v for (tile, cid), v in recency.items() if cid == c.clan_id]
    assert mine, "no recency for the crew at all"
    assert all(-21 < v < -19 for v in mine), sorted(set(round(v, 1) for v in mine))


def test_a_banned_riders_rides_hold_no_crew_ground(db):
    from services import settings
    _settings(db)
    c = _crew(db, "banme", "Banned Crew")
    _ride(db, "banme", c.clan_id, "ban-1", _block(3), km=60.0, days_ago=2)
    acc, _ = territory.accumulate(db, 90, Z)
    assert any(c.clan_id in v for v in acc.values()), "nothing accumulated, proves nothing"
    settings.ban(db, "banme", "fraud")
    acc, _ = territory.accumulate(db, 90, Z)
    assert not any(c.clan_id in v for v in acc.values())
