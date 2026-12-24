"""Lap times from the browser game: who may post them, which ones are kept, and what is shown."""
import json

import pytest
from fastapi.testclient import TestClient

from models import GameLap, Rider, WebSession
from services import game, pairing, settings

ROAD = 4656


@pytest.fixture
def client(db):
    from main import app
    settings.set_crews(db, enabled=True, zoom=14, window_days=90, seed=2, cooldown_days=7,
                       max_members=0, opacity=0.55, creation_open=True)
    return TestClient(app)


def _rider(db, sid, name=None, **over):
    db.add(Rider(store_id=sid, display_name=name or sid.title(), flag="NO", **over))
    db.commit()
    return sid


def _lap(seconds=250.0, wheel="v14", falls=0, **over):
    """A lap ridden at one even speed, after a slow first hundred metres."""
    n, ms = ROAD // 100, int(seconds * 1000)
    step = (ms - 9000) / (ROAD / 100 - 1)
    return {"wheel": wheel, "time_ms": ms, "falls": falls,
            "splits": [int(9000 + step * i) for i in range(n)], **over}


def _key(client, db, sid):
    """A key, minted the way a phone and the game mint one."""
    p = client.post("/api/v1/game/pair").json()
    assert client.post("/api/v1/game/pair/poll", json={"token": p["token"]}).json()["status"] == "waiting"
    r = client.post("/api/v1/pair/confirm", json={"code": p["code"], "store_id": sid})
    assert r.status_code == 200, r.text
    r = client.post("/api/v1/game/pair/poll", json={"token": p["token"]})
    assert r.status_code == 200, r.text
    return r.json()["key"]


def _post(client, key, *laps, track=2):
    return client.post("/api/v1/game/laps", json={"track": track, "laps": list(laps)},
                       headers={"Authorization": f"Bearer {key}"})


def _board(client, **q):
    r = client.get("/api/v1/game/board", params={"track": 2, **q})
    assert r.status_code == 200, r.text
    return r.json()["entries"]


# --- signing in ---------------------------------------------------------------------------

def test_a_scan_gives_the_game_a_key_once(client, db):
    _rider(db, "store-anna", "Anna")
    p = client.post("/api/v1/game/pair").json()
    assert p["url"].endswith("/p/" + p["code"]) and len(p["qr_rows"]) > 20
    what = client.get("/api/v1/pair/describe", params={"code": p["code"]}).json()
    assert what["scope"] == "game" and what["grants"] == ["game_laps"]
    client.post("/api/v1/pair/confirm", json={"code": p["code"], "store_id": "store-anna"})
    r = client.post("/api/v1/game/pair/poll", json={"token": p["token"]})
    assert r.json()["rider"]["name"] == "Anna" and r.json()["key"]
    assert "store-anna" not in r.text and "set-cookie" not in r.headers
    assert client.post("/api/v1/game/pair/poll", json={"token": p["token"]}).status_code == 410


def test_the_two_kinds_of_session_do_not_open_each_others_door(client, db):
    _rider(db, "anna")
    key = _key(client, db, "anna")
    client.cookies.set(pairing.COOKIE, key)
    assert client.post("/api/v1/crews/leave").status_code == 401
    client.cookies.clear()
    db.add(WebSession(session_id="crew-session", store_id="anna", scope="crew"))
    db.commit()
    assert _post(client, "crew-session", _lap()).status_code == 401


def test_each_screen_refuses_the_others_code(client, db):
    _rider(db, "anna")
    mine = client.post("/api/v1/game/pair").json()
    theirs = client.post("/api/v1/pair/start").json()
    for p in (mine, theirs):
        client.post("/api/v1/pair/confirm", json={"code": p["code"], "store_id": "anna"})
    assert client.get("/api/v1/pair/poll", params={"token": mine["token"]}).status_code == 410
    assert client.post("/api/v1/game/pair/poll", json={"token": theirs["token"]}).status_code == 410
    # and neither was used up by asking at the wrong door
    assert client.post("/api/v1/game/pair/poll", json={"token": mine["token"]}).json()["key"]
    assert client.get("/api/v1/pair/poll", params={"token": theirs["token"]}).json()["status"] == "paired"


def test_the_game_works_while_crews_are_switched_off(client, db):
    _rider(db, "anna")
    settings.set_crews(db, enabled=False, zoom=14, window_days=90, seed=2, cooldown_days=7,
                       max_members=0, opacity=0.55, creation_open=True)
    assert client.post("/api/v1/pair/start").status_code == 404
    assert _post(client, _key(client, db, "anna"), _lap()).json()["saved"] == 1


def test_signing_out_ends_the_key(client, db):
    _rider(db, "anna")
    key = _key(client, db, "anna")
    client.post("/api/v1/game/signout", headers={"Authorization": f"Bearer {key}"})
    assert _post(client, key, _lap()).status_code == 401


@pytest.mark.parametrize("head", [{}, {"Authorization": "Bearer nope"}, {"Authorization": "Basic x"}])
def test_no_key_no_laps(client, db, head):
    assert client.post("/api/v1/game/laps", json={"track": 2, "laps": [_lap()]}, headers=head).status_code == 401
    assert db.query(GameLap).count() == 0


@pytest.mark.parametrize("token", [None, "", "nope", 5, {"a": 1}])
def test_a_strange_token_is_an_answer_not_an_error(client, db, token):
    assert client.post("/api/v1/game/pair/poll", json={"token": token}).status_code == 410


# --- which laps are kept ------------------------------------------------------------------

def test_only_the_best_lap_on_a_wheel_stays(client, db):
    _rider(db, "anna")
    key = _key(client, db, "anna")
    assert _post(client, key, _lap(260)).json()["saved"] == 1
    assert _post(client, key, _lap(270)).json()["saved"] == 0
    assert _post(client, key, _lap(251.2, falls=2)).json()["saved"] == 1
    row = db.query(GameLap).one()
    assert (row.time_ms, row.falls) == (251200, 2)


@pytest.mark.parametrize("bad,why", [
    (dict(seconds=100), "too_fast"),
    (dict(seconds=140), "too_fast"),
    (dict(splits=[9000 + 5000 * i - (3500 if i == 20 else 0) for i in range(46)]), "too_fast"),
    (dict(splits=[]), "bad_splits"),
    (dict(splits=[9000] * 46), "bad_splits"),
    (dict(splits=["9000"] * 46), "bad_splits"),
    (dict(splits=list(range(200000, 246000, 1000))), "too_fast"),
    (dict(splits=[1000 + 5000 * i for i in range(46)]), "bad_splits"),
    (dict(time_ms=249.5), "bad_lap"),
    (dict(time_ms=True), "bad_lap"),
    (dict(falls=-1), "bad_lap"),
    (dict(wheel="<b>x</b>"), "bad_lap"),
    (dict(wheel=None), "bad_lap"),
])
def test_a_lap_nobody_could_ride_is_refused(client, db, bad, why):
    _rider(db, "anna")
    r = _post(client, _key(client, db, "anna"), _lap(**bad))
    assert r.status_code == 200 and list(r.json()["refused"].values()) == [why]
    assert db.query(GameLap).count() == 0


def test_one_bad_lap_does_not_cost_the_good_ones(client, db):
    _rider(db, "anna")
    r = _post(client, _key(client, db, "anna"), "x", _lap(90, "p6"), _lap(250, "v14")).json()
    assert r["saved"] == 1 and r["refused"] == {"?": "bad_lap", "p6": "too_fast"}


@pytest.mark.parametrize("body", [{}, {"track": 2}, {"track": 2, "laps": []}, {"track": 2, "laps": "x"}])
def test_an_empty_post_is_refused(client, db, body):
    _rider(db, "anna")
    head = {"Authorization": f"Bearer {_key(client, db, 'anna')}"}
    assert client.post("/api/v1/game/laps", json=body, headers=head).status_code == 422


def test_posts_are_limited(client, db, monkeypatch):
    from web import game_api
    monkeypatch.setattr(game_api, "POSTS_PER_HOUR", 2)
    _rider(db, "anna")
    key = _key(client, db, "anna")
    codes = [_post(client, key, _lap()).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


# --- the board ----------------------------------------------------------------------------

def test_the_board_has_one_row_per_rider_fastest_first(client, db):
    for sid, laps in {"anna": [_lap(250, "p6"), _lap(262, "v14")], "ben": [_lap(255, "v14")],
                      "cleo": [_lap(248, "p6", 1)]}.items():
        _rider(db, sid)
        assert _post(client, _key(client, db, sid), *laps).json()["saved"] == len(laps)
    assert [(e["name"], e["wheel"]) for e in _board(client)] == [("Cleo", "p6"), ("Anna", "p6"), ("Ben", "v14")]
    assert [e["name"] for e in _board(client, wheel="v14")] == ["Ben", "Anna"]
    assert _board(client, track=3) == [] and len(_board(client, limit=1)) == 1
    assert _board(client)[0] == {"id": db.get(Rider, "cleo").public_id, "name": "Cleo", "flag": "NO",
                                 "has_avatar": False, "wheel": "p6", "time_ms": 248000, "falls": 1}


def test_the_board_leaves_out_who_other_boards_leave_out(client, db):
    from models import utcnow
    for sid in ("anna", "ben", "cleo", "dan"):
        _rider(db, sid)
        _post(client, _key(client, db, sid), _lap())
    db.get(Rider, "ben").consent_public = False
    db.get(Rider, "cleo").deleted_at = utcnow()
    db.commit()
    settings.ban(db, "dan", "fake laps")
    r = client.get("/api/v1/game/board", params={"track": 2})
    assert [e["name"] for e in r.json()["entries"]] == ["Anna"]


def test_nothing_the_game_reads_holds_a_store_id(client, db):
    _rider(db, "store-id-anna", "Anna")
    _post(client, _key(client, db, "store-id-anna"), _lap())
    assert "store-id-anna" not in client.get("/api/v1/game/board", params={"track": 2}).text


def test_purging_a_rider_takes_the_laps_along(client, db):
    from services.identity import purge_rider
    _rider(db, "anna")
    _post(client, _key(client, db, "anna"), _lap())
    assert purge_rider(db, "anna") and db.query(GameLap).count() == 0


# --- other sites --------------------------------------------------------------------------

def test_other_sites_reach_the_game_and_nothing_else(client, db):
    head = {"Origin": "https://eucgame.ried.no"}
    r = client.get("/api/v1/game/board", params={"track": 2}, headers=head)
    assert r.headers["access-control-allow-origin"] == "*"
    assert "access-control-allow-credentials" not in r.headers
    r = client.options("/api/v1/game/laps", headers={**head, "Access-Control-Request-Method": "POST",
                                                     "Access-Control-Request-Headers": "authorization,content-type"})
    assert r.status_code == 200 and "authorization" in r.headers["access-control-allow-headers"].lower()
    r = client.post("/api/v1/game/laps", json={"laps": []}, headers=head)
    assert r.status_code == 401 and r.headers["access-control-allow-origin"] == "*"
    for path in ("/api/v1/countries", "/api/v1/crews/me"):
        assert "access-control-allow-origin" not in client.get(path, headers=head).headers


def test_the_checks_accept_the_slowest_and_the_fastest_honest_lap():
    assert game.problem(2, _lap(180, "p6")) is None
    assert game.problem(2, _lap(900, "mten", 12)) is None
    assert json.dumps(_lap())      # what the game sends is plain JSON
