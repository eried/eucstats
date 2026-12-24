"""The device API (/api/v1/push/*), and every way a crew-pass session can end."""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from models import ClanMember, PushSubscription, PushTopic, WebSession, utcnow
from services import crews, pairing, push, settings

from test_crews_http import _rider, _set_crews, _signed_in


# Shaped like a browser's: a 65-byte P-256 point and a 16-byte auth secret.
PK = "BAABAgMEBQYHCAkKCwwNDg8QERITFBUWFxgZGhscHR4fICEiIyQlJicoKSorLC0uLzAxMjM0NTY3ODk6Ozw9Pj8"
AU = "AAECAwQFBgcICQoLDA0ODw"


def _subbody(ep="https://push.example/dev1", topics=("crew:join", "crew:lost"), lang="en"):
    return {"subscription": {"endpoint": ep, "keys": {"p256dh": PK, "auth": AU}},
            "lang": lang, "topics": list(topics)}


@pytest.fixture
def client(db):
    from main import app
    _set_crews(db, enabled=True)
    settings.set_push(db, True)
    return TestClient(app)


def _crew(db, leader="lead", member="mem", officer=None):
    for sid in (leader, member, officer):
        if sid:
            _rider(db, sid)
    c = crews.create(db, leader, "Night Owls")
    for sid in (member, officer):
        if sid:
            crews.join(db, sid, c.clan_id)
            m = db.query(ClanMember).filter_by(clan_id=c.clan_id, store_id=sid).one()
            m.status = "active"
            if sid == officer:
                m.role = "officer"
            db.commit()
    return c


def _topic_ids(resp):
    return {t["id"] for t in resp.json()["topics"]}


def test_key_is_served(client):
    r = client.get("/api/v1/push/key")
    assert r.status_code == 200 and len(r.json()["key"]) == 87


def test_signed_out_state_offers_no_crew_topics(client, db):
    r = client.post("/api/v1/push/state", json={"endpoint": None})
    j = r.json()
    assert j["enabled"] is True and j["signed_in"] is False and j["known"] is False
    assert not any(t.startswith("crew:") for t in _topic_ids(r))


def test_member_sees_join_and_lost_but_not_request(client, db):
    _crew(db)
    _signed_in(client, db, "mem")
    ids = _topic_ids(client.post("/api/v1/push/state", json={"endpoint": None}))
    assert ids == {"crew:join", "crew:lost"}


@pytest.mark.parametrize("who", ["lead", "off"])
def test_leader_and_officer_also_see_request(client, db, who):
    _crew(db, officer="off")
    _signed_in(client, db, who)
    ids = _topic_ids(client.post("/api/v1/push/state", json={"endpoint": None}))
    assert ids == {"crew:join", "crew:lost", "crew:request"}


def test_subscribe_twice_is_one_row_with_the_new_language(client, db):
    _crew(db)
    _signed_in(client, db, "mem")
    assert client.post("/api/v1/push/subscribe", json=_subbody(lang="en")).status_code == 200
    r = client.post("/api/v1/push/subscribe", json=_subbody(lang="de", topics=("crew:lost",)))
    assert r.status_code == 200
    assert r.json()["known"] is True and r.json()["following"] == ["crew:lost"]
    db.expire_all()
    rows = db.query(PushSubscription).all()
    assert len(rows) == 1 and rows[0].lang == "de" and rows[0].store_id == "mem"
    assert [t.topic for t in db.query(PushTopic).all()] == ["crew:lost"]


def test_forbidden_topic_is_dropped(client, db):
    _crew(db)
    _signed_in(client, db, "mem")
    r = client.post("/api/v1/push/subscribe",
                    json=_subbody(topics=("crew:join", "crew:request", "nope:x")))
    assert r.json()["following"] == ["crew:join"]


def test_bad_endpoint_is_refused(client, db):
    for ep in ("http://push.example/x", "https://p/" + "x" * 1100, ""):
        assert client.post("/api/v1/push/subscribe", json=_subbody(ep=ep)).status_code == 422


def test_subscribe_refused_while_switched_off(client, db):
    _crew(db)
    _signed_in(client, db, "mem")
    settings.set_push(db, False)
    r = client.post("/api/v1/push/subscribe", json=_subbody())
    assert r.status_code == 403 and "push_disabled" in r.text
    assert client.post("/api/v1/push/state", json={"endpoint": None}).json()["enabled"] is False


def test_unsubscribe_forgets_the_device(client, db):
    _crew(db)
    _signed_in(client, db, "mem")
    client.post("/api/v1/push/subscribe", json=_subbody())
    assert client.post("/api/v1/push/unsubscribe",
                       json={"endpoint": "https://push.example/dev1"}).json() == {"ok": True}
    db.expire_all()
    assert db.query(PushSubscription).count() == 0 and db.query(PushTopic).count() == 0


def _age_all_sessions(db):
    for ws in db.query(WebSession).all():
        ws.last_used = utcnow() - pairing.SESSION_TTL - timedelta(days=1)
    db.commit()


@pytest.mark.parametrize("how", ["signout", "revoke_all", "session_expiry", "sweep"])
def test_every_way_a_session_ends_drops_crew_topics(client, db, how):
    _crew(db)
    sess = _signed_in(client, db, "mem")
    assert client.post("/api/v1/push/subscribe", json=_subbody()).status_code == 200
    assert db.query(PushTopic).count() == 2
    if how == "signout":
        client.post("/api/v1/crews/signout")
    elif how == "revoke_all":
        pairing.revoke_all(db, "mem")
    elif how == "session_expiry":
        _age_all_sessions(db)
        assert pairing.session(db, sess) is None
    else:
        _age_all_sessions(db)
        pairing.sweep(db)
    db.expire_all()
    assert db.query(PushTopic).filter(PushTopic.topic.like("crew:%")).count() == 0
    assert db.query(PushSubscription).count() == 0        # it followed nothing else


def test_signed_out_device_still_known_can_see_what_it_follows(client, db):
    """A device subscribed before the session rule existed: the dialog must offer Turn off."""
    db.add(PushSubscription(endpoint="https://push.example/old", p256dh="k", auth="a"))
    db.add(PushTopic(endpoint="https://push.example/old", topic="crew:join"))
    db.commit()
    j = client.post("/api/v1/push/state", json={"endpoint": "https://push.example/old"}).json()
    assert j["signed_in"] is False and j["known"] is True and j["following"] == ["crew:join"]


def test_admin_switch_saves(client, db, monkeypatch):
    from web import admin_crews
    monkeypatch.setattr(admin_crews, "_guard", lambda request: None)
    settings.set_push(db, False)
    r = client.post("/admin/crews/push", data={"push_enabled": "on"}, follow_redirects=False)
    assert r.status_code == 303
    assert settings.get_push(db)["enabled"] is True
    client.post("/admin/crews/push", data={}, follow_redirects=False)
    assert settings.get_push(db)["enabled"] is False
    html = admin_crews._page(db)
    assert 'action="/admin/crews/push"' in html and "Send notifications" in html
    assert "name=push_enabled>" in html and "0 device(s)" in html


def test_malformed_keys_are_refused_at_subscribe(client, db):
    _crew(db)
    _signed_in(client, db, "mem")
    body = _subbody()
    body["subscription"]["keys"] = {"p256dh": "abc", "auth": "au"}
    assert client.post("/api/v1/push/subscribe", json=body).status_code == 422


def test_a_subscription_following_nothing_is_not_stored(client, db):
    r = client.post("/api/v1/push/subscribe", json=_subbody(topics=("crew:join",)))  # signed out
    assert r.status_code == 200 and r.json()["known"] is False
    db.expire_all()
    assert db.query(PushSubscription).count() == 0


def test_state_reports_the_devices_language(client, db):
    _crew(db)
    _signed_in(client, db, "mem")
    client.post("/api/v1/push/subscribe", json=_subbody(lang="pl"))
    j = client.post("/api/v1/push/state", json={"endpoint": "https://push.example/dev1"}).json()
    assert j["lang"] == "pl"


@pytest.mark.parametrize("topics", [5, [{}], [["crew:join"]], "crew:join", {"a": 1}])
def test_malformed_topics_are_refused_not_a_server_error(client, db, topics):
    _crew(db)
    _signed_in(client, db, "mem")
    body = _subbody()
    body["topics"] = topics
    assert client.post("/api/v1/push/subscribe", json=body).status_code == 422


def test_a_second_tap_racing_the_first_is_harmless(client, db, monkeypatch):
    """Two Turn on requests at once: the loser finds the row already written by the winner
    between its lookup and its insert. It must still answer 200 with the device known."""
    from sqlalchemy.orm import Session
    _crew(db)
    _signed_in(client, db, "mem")
    assert client.post("/api/v1/push/subscribe", json=_subbody()).status_code == 200
    real = Session.get
    seen = {"n": 0}

    def stale_get(self, cls, ident, *a, **k):
        if cls is PushSubscription and seen["n"] == 0:
            seen["n"] += 1
            return None                 # the lookup ran before the other request committed
        return real(self, cls, ident, *a, **k)

    monkeypatch.setattr(Session, "get", stale_get)
    r = client.post("/api/v1/push/subscribe", json=_subbody(lang="de"))
    assert r.status_code == 200 and r.json()["known"] is True
    db.expire_all()
    rows = db.query(PushSubscription).all()
    assert len(rows) == 1 and rows[0].lang == "de"


def test_a_subscription_to_an_unknown_push_host_is_refused(client):
    """The server POSTs to whatever endpoint is stored, so it only stores the push services
    browsers actually use. Anything else could point it at any host on the internet."""
    from web import push_api
    r = client.post("/api/v1/push/subscribe", json=_subbody(ep="https://evil.example.org/x"))
    assert r.status_code == 422, r.text
    if True:
        for ep in ("https://fcm.googleapis.com/fcm/send/abc",
                   "https://updates.push.services.mozilla.com/wpush/v2/abc",
                   "https://web.push.apple.com/abc",
                   "https://wns2-db5p.notify.windows.com/w/?token=abc"):
            assert push_api._push_host_ok(ep), ep


def test_one_rider_keeps_at_most_five_devices(db):
    import models
    from services import push as push_svc
    for i in range(7):
        db.add(models.PushSubscription(endpoint=f"https://push.example/cap{i}", p256dh="x",
                                       auth="y", store_id="capper",
                                       created_at=models.utcnow() + __import__("datetime").timedelta(seconds=i)))
    db.commit()
    push_svc.cap_devices(db, "capper")
    left = sorted(r.endpoint for r in db.query(models.PushSubscription).filter_by(store_id="capper"))
    assert left == [f"https://push.example/cap{i}" for i in range(2, 7)]
