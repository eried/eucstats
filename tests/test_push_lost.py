"""Squares taken: rides only, one alert per crew every six hours, losses added up meanwhile."""
import json

import pytest
from fastapi.testclient import TestClient

from models import ClanMember, PushSubscription, PushTopic
from services import crews, push, push_crew, settings

from test_crews_http import _rider, _set_crews


class _List(list):
    clock: dict


@pytest.fixture
def sent(monkeypatch, db):
    calls = _List()
    monkeypatch.setattr(push, "_send_one", lambda sub, payload: calls.append(
        (sub["endpoint"], json.loads(payload))) or 201)
    monkeypatch.setattr(push, "SYNC", True)
    clock = {"t": 1_000_000.0}
    monkeypatch.setattr(push_crew, "_now", lambda: clock["t"])
    settings.set_push(db, True)
    calls.clock = clock
    return calls


@pytest.fixture
def world(db):
    """Two crews: Owls (a1, a2) lose ground to Wolves (b1, b2). Each rider has a device."""
    for sid in ("a1", "a2", "b1", "b2"):
        _rider(db, sid)
    owls = crews.create(db, "a1", "Night Owls")
    wolves = crews.create(db, "b1", "Wheel Wolves")
    for c in (owls, wolves):
        c.join_policy = "open"
    db.commit()
    crews.join(db, "a2", owls.clan_id)
    crews.join(db, "b2", wolves.clan_id)
    for sid in ("a1", "a2", "b1", "b2"):
        ep = f"https://push.example/{sid}"
        db.add(PushSubscription(endpoint=ep, p256dh="k", auth="a", store_id=sid, session_id=sid))
        db.add(PushTopic(endpoint=ep, topic="crew:lost"))
    db.commit()
    return owls, wolves


def _acc(owls, wolves, tiles, wolf_riders=("b1",)):
    return {t: {wolves.clan_id: [5.0, set(wolf_riders)], owls.clan_id: [1.0, {"a1"}]}
            for t in tiles}


def _lost(owls, wolves, tiles):
    return {owls.clan_id: {wolves.clan_id: list(tiles)}}


def _tiles(n, start=0):
    return [f"14/{8000 + i}/4000" for i in range(start, start + n)]


def _to(sent):
    return sorted(ep.rsplit("/", 1)[1] for ep, _ in sent)


@pytest.fixture
def primed(db, world, sent):
    """One call to take the first snapshot, so later calls can see movers."""
    owls, wolves = world
    assert push_crew.crew_squares_lost(db, {}, {}) == 0
    return owls, wolves


def test_first_call_only_takes_a_snapshot(db, world, sent):
    owls, wolves = world
    t = _tiles(3)
    assert push_crew.crew_squares_lost(db, _acc(owls, wolves, t), _lost(owls, wolves, t)) == 0
    assert sent == []
    assert json.loads(settings.get_meta(db, "push_members_snapshot"))["a1"] == owls.clan_id


def test_ridden_loss_alerts_with_count_and_taker(db, primed, sent):
    owls, wolves = primed
    t = _tiles(4)
    assert push_crew.crew_squares_lost(db, _acc(owls, wolves, t), _lost(owls, wolves, t)) == 1
    assert _to(sent) == ["a1", "a2"]
    p = sent[0][1]
    assert p["title"] == "Night Owls"
    assert p["body"] == "Wheel Wolves took 4 of your squares."
    assert p["url"].startswith("/#crews/lost/")


def test_loss_from_a_rider_switching_crews_is_ignored(db, primed, sent):
    owls, wolves = primed
    crews.leave(db, "a2")
    m = crews.join(db, "a2", wolves.clan_id) if crews.cooldown_until(db, "a2") is None else None
    if m is None:            # cooldown on: move them by hand, as a backfill would
        db.add(ClanMember(clan_id=wolves.clan_id, store_id="a2", status="active", role="member"))
        db.commit()
    t = _tiles(3)
    acc = _acc(owls, wolves, t, wolf_riders=("a2",))
    assert push_crew.crew_squares_lost(db, acc, _lost(owls, wolves, t)) == 0
    assert sent == []


def test_second_loss_inside_six_hours_waits_and_is_added(db, primed, sent):
    owls, wolves = primed
    t1, t2, t3 = _tiles(2), _tiles(3, 10), _tiles(5, 20)
    assert push_crew.crew_squares_lost(db, _acc(owls, wolves, t1), _lost(owls, wolves, t1)) == 1
    sent.clear()
    # one hour later: quiet, added up
    _advance(sent, 3600)
    assert push_crew.crew_squares_lost(db, _acc(owls, wolves, t2), _lost(owls, wolves, t2)) == 0
    assert sent == []
    # six hours and a minute after the first alert: one alert with 3 + 5
    _advance(sent, 5 * 3600 + 60)
    assert push_crew.crew_squares_lost(db, _acc(owls, wolves, t3), _lost(owls, wolves, t3)) == 1
    assert sent[0][1]["body"] == "Wheel Wolves took 8 of your squares."


def _advance(sent, s):
    sent.clock["t"] += s


def test_two_takers_say_and_others(db, primed, sent):
    owls, wolves = primed
    _rider(db, "c1")
    foxes = crews.create(db, "c1", "Red Foxes")
    db.commit()
    push_crew.crew_squares_lost(db, {}, {})          # snapshot now knows c1
    tw, tf = _tiles(3), _tiles(1, 30)
    acc = {**_acc(owls, wolves, tw), **{t: {foxes.clan_id: [5.0, {"c1"}]} for t in tf}}
    lost = {owls.clan_id: {wolves.clan_id: tw, foxes.clan_id: tf}}
    assert push_crew.crew_squares_lost(db, acc, lost) == 1
    assert sent[0][1]["body"] == "Wheel Wolves and others took 4 of your squares."


def test_alert_tiles_fetchable_and_capped_at_300(db, primed, sent):
    owls, wolves = primed
    t = _tiles(320)
    push_crew.crew_squares_lost(db, _acc(owls, wolves, t), _lost(owls, wolves, t))
    alert_id = sent[0][1]["url"].rsplit("/", 1)[1]
    _set_crews(db, enabled=True)
    from main import app
    r = TestClient(app).get(f"/api/v1/push/alert/{alert_id}")
    assert r.status_code == 200
    j = r.json()
    assert j["crew"] == "Wheel Wolves" and j["slug"] == owls.slug and len(j["tiles"]) == 300
    assert TestClient(app).get("/api/v1/push/alert/nope").status_code == 404


def test_rebuild_survives_a_failing_push(db, monkeypatch):
    from services import territory

    def boom(*a, **k):
        raise RuntimeError("push down")

    monkeypatch.setattr(push_crew, "crew_squares_lost", boom)
    _set_crews(db, enabled=True)
    rep = territory.rebuild(db)
    assert "tiles" in rep


def test_rebuild_hands_lost_tiles_to_push(db, monkeypatch):
    """territory.rebuild passes acc and {loser: {winner: [tiles]}} on."""
    from services import territory
    seen = {}
    monkeypatch.setattr(push_crew, "crew_squares_lost",
                        lambda db, acc, lost: seen.update(acc=acc, lost=lost) or 0)
    _set_crews(db, enabled=True)
    territory.rebuild(db)
    assert isinstance(seen.get("acc"), dict) and isinstance(seen.get("lost"), dict)


def test_a_send_that_blows_up_keeps_the_count_for_the_next_redraw(db, primed, sent, monkeypatch):
    owls, wolves = primed
    t1, t2 = _tiles(3), _tiles(2, 10)
    real = push.publish

    def boom(*a, **k):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(push, "publish", boom)
    assert push_crew.crew_squares_lost(db, _acc(owls, wolves, t1), _lost(owls, wolves, t1)) == 0
    assert sent == []
    # the next redraw, minutes later: the 3 squares were not lost and the quiet period
    # did not start, so they go out now together with the new 2
    monkeypatch.setattr(push, "publish", real)
    _advance(sent, 300)
    assert push_crew.crew_squares_lost(db, _acc(owls, wolves, t2), _lost(owls, wolves, t2)) == 1
    assert sent[0][1]["body"] == "Wheel Wolves took 5 of your squares."
