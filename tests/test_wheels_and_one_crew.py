"""The wheels page survives a wheel with no name, and a rider can only be in one crew."""
import sqlite3
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

import models
from database import ensure_indexes
from main import app
from services import crews, settings
from test_admin_rows_escaped import _signed_in


def _rider(db, sid):
    then = models.utcnow() - timedelta(days=2)
    db.add(models.Rider(store_id=sid, display_name=sid, platform="google_play"))
    db.commit()
    db.add(models.Trip(trip_uuid=f"seed-{sid}", rider_store_id=sid, distance_km=5.0,
                       validation_status="validated", start_utc=then, end_utc=then))
    db.commit()


def test_a_name_fix_that_matches_a_nameless_wheel_does_not_break_the_page(db):
    _rider(db, "nameless")
    db.add(models.Wheel(wheel_id="w-nameless", rider_store_id="nameless", brand=None, model=None))
    db.commit()
    changes = [{"wheel_id": "w-nameless", "brand": None, "model": None,
                "new_brand": "Nosfet", "new_model": None}]
    from unittest.mock import patch
    with patch.object(settings, "name_fix_changes", lambda db, rules=None: changes):
        with TestClient(app) as client:
            _signed_in(client)
            r = client.get("/admin/wheels")
    assert r.status_code == 200
    assert "<b>Nosfet · ?</b>" in r.text


def _two_crews(db, tag):
    for s in ("a", "b", "x"):
        _rider(db, f"{tag}-{s}")
    return (crews.create(db, f"{tag}-a", f"{tag} One", join_policy="open"),
            crews.create(db, f"{tag}-b", f"{tag} Two", join_policy="open"))


def test_the_database_refuses_a_second_open_membership(db):
    one, two = _two_crews(db, "dbl")
    crews.join(db, "dbl-x", one.clan_id)
    db.add(models.ClanMember(clan_id=two.clan_id, store_id="dbl-x", status="active"))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_past_memberships_do_not_count(db):
    one, two = _two_crews(db, "past")
    crews.join(db, "past-x", one.clan_id)
    crews.leave(db, "past-x")
    db.add(models.ClanMember(clan_id=two.clan_id, store_id="past-x", status="active"))
    db.commit()
    assert crews.membership(db, "past-x").clan_id == two.clan_id


@pytest.mark.parametrize("act", ["join", "create"])
def test_losing_the_race_reads_as_already_in_a_crew(db, monkeypatch, act):
    """Two taps at once both pass the check; the loser gets a sentence, not a 500."""
    one, two = _two_crews(db, f"race{act}")
    sid = f"race{act}-x"
    crews.join(db, sid, one.clan_id)
    monkeypatch.setattr(crews, "membership", lambda db, s: None)     # the stale read
    with pytest.raises(crews.CrewError) as e:
        if act == "join":
            crews.join(db, sid, two.clan_id)
        else:
            crews.create(db, sid, "Race Three")
    assert e.value.code == "already_in_crew"
    rows = db.query(models.ClanMember).filter_by(store_id=sid, left_at=None).all()
    assert [m.clan_id for m in rows] == [one.clan_id]


def test_old_duplicates_do_not_stop_the_server_from_starting(tmp_path):
    p = str(tmp_path / "old.db")
    con = sqlite3.connect(p)
    con.execute("CREATE TABLE clan_members (clan_id TEXT, store_id TEXT, left_at DATETIME)")
    con.executemany("INSERT INTO clan_members VALUES (?, 'r', NULL)", [("c1",), ("c2",)])
    con.commit()
    assert ensure_indexes(p) == []
    con.execute("DELETE FROM clan_members WHERE clan_id='c2'")
    con.commit()
    con.close()
    assert ensure_indexes(p) == ["ux_clan_members_one_open"]
