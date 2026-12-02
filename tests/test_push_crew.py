"""Join and request alerts: who gets them, and that a failing sender never breaks a join."""
import json

import pytest

from models import ClanMember, PushSubscription, PushTopic, Rider
from services import crews, push, settings

from conftest import HANDLE
from test_crews_http import _rider


@pytest.fixture
def sent(monkeypatch, db):
    calls = []
    monkeypatch.setattr(push, "_send_one", lambda sub, payload: calls.append(
        (sub["endpoint"], json.loads(payload))) or 201)
    monkeypatch.setattr(push, "SYNC", True)
    settings.set_push(db, True)
    return calls


def _device(db, store_id, topics=("crew:join", "crew:request", "crew:lost")):
    ep = f"https://push.example/{store_id}"
    db.add(PushSubscription(endpoint=ep, p256dh="k", auth="a", store_id=store_id,
                            session_id=f"s-{store_id}"))
    for t in topics:
        db.add(PushTopic(endpoint=ep, topic=t))
    db.commit()
    return ep


def _crew(db, policy="open"):
    for sid in ("lead", "off", "mem", "new"):
        _rider(db, sid)
    c = crews.create(db, "lead", "Night Owls")
    c.join_policy = "open"
    db.commit()
    crews.join(db, "off", c.clan_id)
    crews.join(db, "mem", c.clan_id)
    db.query(ClanMember).filter_by(clan_id=c.clan_id, store_id="off").one().role = "officer"
    c.join_policy = policy
    db.commit()
    for sid in ("lead", "off", "mem", "new"):
        _device(db, sid)
    return c


def _to(sent):
    return sorted(ep.rsplit("/", 1)[1] for ep, _ in sent)


def test_open_join_tells_the_others_not_the_joiner(db, sent):
    c = _crew(db, "open")
    crews.join(db, "new", c.clan_id)
    assert _to(sent) == ["lead", "mem", "off"]
    p = sent[0][1]
    assert p["title"] == "Night Owls"
    assert p["body"] == "New joined the crew. You are 4 riders now."
    assert p["tag"].startswith("crew:join")


def test_request_goes_to_leader_and_officers_only(db, sent):
    c = _crew(db, "approval")
    crews.join(db, "new", c.clan_id)
    assert _to(sent) == ["lead", "off"]
    assert sent[0][1]["body"] == "New asks to join. Tap to let them in."
    assert sent[0][1]["url"] == "/#crews/mine/requests"


def test_letting_someone_in_tells_the_members(db, sent):
    c = _crew(db, "approval")
    crews.join(db, "new", c.clan_id)
    sent.clear()
    crews.decide(db, "lead", c.clan_id, "new", True)
    # the leader who let them in already knows: only the others are told
    assert _to(sent) == ["mem", "off"]
    assert all(p["tag"].startswith("crew:join") for _, p in sent)


def test_an_officer_letting_someone_in_is_not_told_but_the_leader_is(db, sent):
    c = _crew(db, "approval")
    crews.join(db, "new", c.clan_id)
    sent.clear()
    crews.decide(db, "off", c.clan_id, "new", True)
    assert _to(sent) == ["lead", "mem"]


def test_declining_sends_nothing(db, sent):
    c = _crew(db, "approval")
    crews.join(db, "new", c.clan_id)
    sent.clear()
    crews.decide(db, "lead", c.clan_id, "new", False)
    assert sent == []


def test_a_failing_sender_never_breaks_join(db, sent, monkeypatch):
    c = _crew(db, "open")

    def boom(*a, **k):
        raise RuntimeError("push service down")

    monkeypatch.setattr(push, "publish", boom)
    m = crews.join(db, "new", c.clan_id)
    assert m.status == "active"
    assert crews.membership(db, "new").clan_id == c.clan_id


def test_tap_url_never_contains_a_store_id(db, sent):
    c = _crew(db, "open")
    crews.join(db, "new", c.clan_id)
    url = sent[0][1]["url"]
    assert url == "/#crews/mine/rider/" + HANDLE("new")
    assert "new" not in url.rsplit("/", 1)[1] or HANDLE("new") == url.rsplit("/", 1)[1]


def test_a_polluted_handle_is_reminted_before_it_reaches_a_tap_url(db, sent):
    """The join link goes to every member, so it gets the roster's guard: a handle that is not
    the 16-hex shape is replaced, never published (and never "None")."""
    from models import publishable_handle
    c = _crew(db, "open")
    r = db.get(Rider, "new")
    r.public_id = "new"            # a store_id where a handle belongs
    db.commit()
    crews.join(db, "new", c.clan_id)
    handle = sent[0][1]["url"].rsplit("/", 1)[1]
    assert publishable_handle(handle) and handle != "new"
    db.expire_all()
    assert db.get(Rider, "new").public_id == handle


def test_a_second_join_does_not_replace_the_first_on_the_phone(db, sent):
    # a phone replaces a notification that has the same tag; two riders joining are two alerts
    c = _crew(db, "open")
    crews.join(db, "new", c.clan_id)
    first = {p["tag"] for _, p in sent}
    sent.clear()
    _rider(db, "new2", "New Two")
    crews.join(db, "new2", c.clan_id)
    second = {p["tag"] for _, p in sent}
    assert len(first) == 1 and len(second) == 1  # one event, one tag on every device
    assert first != second
