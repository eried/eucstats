"""The crew API over HTTP, which nothing tested at all.

Both earlier crew suites stop at the service boundary, so everything that only exists in the
route layer was unverified: the gate's 404 and the exact `crews_disabled` string the client
string-matches on, the 401, the `{"code": ..., "detail": ...}` envelope the whole client error
map is built on, the member cap, the creation switch, and the `/crews/me` payload the panel
renders from. A reviewer pointed out that the fix for the take-over button was tested as a
service function and never as the field the browser actually reads, which is the half that
can break without a single test going red.
"""
import json
import re

import pytest
from fastapi.testclient import TestClient

from models import Clan, ClanMember, Rider, Trip, utcnow
from services import crews, pairing, settings, territory

from conftest import HANDLE


# Written out rather than read back from get_crews: the config is cached in the process and
# the per-test schema reset does not clear that cache, so basing one test's settings on
# whatever the last one left behind made them pass alone and fail together.
_CREW_DEFAULTS = dict(enabled=True, zoom=14, window_days=90, seed=2, cooldown_days=7,
                      max_members=0, opacity=0.55, creation_open=True)


def _set_crews(db, **over):
    settings.set_crews(db, **{**_CREW_DEFAULTS, **over})


@pytest.fixture
def client(db):
    """Crews are off on a fresh install, which is the right default and the wrong starting
    point for a suite about them."""
    from main import app
    _set_crews(db, enabled=True)
    return TestClient(app)


def _rider(db, sid, name=None):
    db.add(Rider(store_id=sid, display_name=name or sid.title(), flag="NO"))
    db.commit()
    db.add(Trip(trip_uuid=f"h-{sid}", rider_store_id=sid, distance_km=5.0,
                validation_status="validated", start_utc=utcnow(), end_utc=utcnow()))
    db.commit()
    return sid


def _signed_in(client, db, sid):
    """A real pass, minted the way a phone mints one.

    The jar is cleared first: httpx keeps one cookie per (name, domain, path) and the poll
    response sets its own, so signing a second rider in without this leaves two and every
    later read raises CookieConflict.
    """
    client.cookies.clear()
    p = pairing.start(db, purpose="rider")
    pairing.confirm(db, p["code"], sid)
    r = client.get("/api/v1/pair/poll", params={"token": p["token"]})
    assert r.status_code == 200, r.text
    sess = r.cookies.get(pairing.COOKIE)
    client.cookies.clear()
    client.cookies.set(pairing.COOKIE, sess)
    return sess


def _err(resp) -> dict:
    """The envelope the client unpacks: a JSON object inside HTTPException.detail."""
    return json.loads(resp.json()["detail"])


def test_crews_me_carries_the_territory_the_dock_badge_reads(client, db):
    """`/crews/me` must report the crew's territory, because the panel reads it from there.

    It did not, and nothing noticed for several rounds. The dock badge compares a stored
    snapshot of your crew's squares against the one in this response; the key was absent, the
    client's `|| {}` turned that into zero squares, and a member holding fifteen got a
    permanent "-15". So the badge read "Something moved in your crew" on every load after the
    first, for ever, for every member -- the one channel this feature has for reaching a rider
    with the panel shut, crying wolf from the day it was wired.

    `out["territory"]` existed all along on `/crews/{slug}`, which is why the crew card worked
    and the badge did not. A missing key reading as zero is the shape of the bug; this test is
    the half of it a test can see.
    """
    _rider(db, "tt1")
    _sess = _signed_in(client, db, "tt1")
    client.post("/api/v1/crews", json={"name": "Ground Truth", "join_policy": "open"})

    me = client.get("/api/v1/crews/me").json()
    assert "territory" in me, "the dock badge has nothing to compare against without this"
    terr = me["territory"]
    # every field the panel reads off it, by name: `sinceSnap` keys on `best_tiles` and
    # refuses to take a snapshot at all unless it is a number.
    for k in ("km2", "tiles", "best_km2", "best_tiles", "regions"):
        assert k in terr, k
    assert isinstance(terr["best_tiles"], int)
    # and the same shape the crew-detail endpoint returns, so the two cannot drift
    slug = me["crew"]["slug"]
    detail = client.get(f"/api/v1/crews/{slug}").json()
    assert set(detail["territory"]) == set(terr)


# --- the gate ---------------------------------------------------------------------------

def test_crews_switched_off_answers_with_the_code_the_panel_matches_on(client, db):
    """`crews.js` compares the detail string to the literal "crews_disabled" to decide
    whether to show "Crews are off" instead of a sign-in form. Nothing checked that the
    server still says that word."""
    _set_crews(db, enabled=False)
    r = client.get("/api/v1/crews/me")
    assert r.status_code == 404
    assert r.json()["detail"] == "crews_disabled"


def test_crews_switched_off_does_not_lock_the_console_that_switches_them_on(client, db):
    """The admin console's second factor is a pairing scanned with the same app, completed
    through these two endpoints. Gating them on the kill switch meant: crews off -> the phone
    cannot confirm -> the admin cannot finish signing in -> nobody can turn crews on. Erwin hit
    it on the first real sign-in with the mode off, which is the first time anybody had tried.

    A rider code stays refused, because that is what the switch is for."""
    from services import adminauth
    _set_crews(db, enabled=False)

    admin = adminauth.start_pairing(db)
    r = client.get("/api/v1/pair/describe", params={"code": admin["code"]})
    assert r.status_code == 200, "an admin pairing cannot be described with crews off: " + r.text
    assert r.json()["grants"] == ["admin_console"], r.json()

    # and the rider path is gated exactly as before
    rider = pairing.start(db, purpose="rider")
    r = client.get("/api/v1/pair/describe", params={"code": rider["code"]})
    assert r.status_code == 404 and r.json()["detail"] == "crews_disabled", r.text

    # a code nobody issued is gated too, so this is not a liveness probe for the endpoint
    r = client.get("/api/v1/pair/describe", params={"code": "ZZZZZZ"})
    assert r.status_code == 404 and r.json()["detail"] == "crews_disabled", r.text


def test_the_admin_phone_can_confirm_with_crews_off(client, db):
    """The other half: describing it is no use if confirming it is refused."""
    from services import adminauth
    _rider(db, "adm1")
    _set_crews(db, enabled=False)
    admin = adminauth.start_pairing(db)
    r = client.post("/api/v1/pair/confirm",
                    json={"code": admin["code"], "store_id": "adm1"})
    assert r.status_code == 200, "the admin phone cannot confirm with crews off: " + r.text
    assert r.json()["purpose"] == "admin", r.json()


def test_a_write_without_a_pass_is_a_401(client, db):
    r = client.post("/api/v1/crews", json={"name": "No Pass"})
    assert r.status_code == 401
    assert r.json()["detail"] == "not_paired"


# --- founding ---------------------------------------------------------------------------

def test_founding_over_http_returns_the_crew_and_the_errors_are_envelopes(client, db):
    _rider(db, "h1")
    _signed_in(client, db, "h1")
    r = client.post("/api/v1/crews", json={"name": "Over The Wire", "join_policy": "open"})
    assert r.status_code == 200, r.text
    assert r.json()["crew"]["name"] == "Over The Wire"

    _rider(db, "h2")
    _signed_in(client, db, "h2")
    r = client.post("/api/v1/crews", json={"name": "Over The Wire"})
    assert r.status_code == 400
    assert _err(r)["code"] == "name_taken"


def test_a_folded_crews_name_can_be_used_again_over_http(client, db):
    """The path that used to raise an uncaught IntegrityError and reach the browser as
    "That didn't work"."""
    _rider(db, "f1")
    _signed_in(client, db, "f1")
    client.post("/api/v1/crews", json={"name": "Twice Over", "join_policy": "open"})
    slug = db.query(Clan).filter(Clan.name == "Twice Over").one().slug
    assert client.post(f"/api/v1/crews/{slug}/disband").status_code == 200

    _rider(db, "f2")
    _signed_in(client, db, "f2")
    r = client.post("/api/v1/crews", json={"name": "Twice Over"})
    assert r.status_code == 200, r.text


def test_renaming_onto_a_folded_name_is_a_message_not_a_500(client, db):
    _rider(db, "r1")
    _signed_in(client, db, "r1")
    client.post("/api/v1/crews", json={"name": "Gone Already", "join_policy": "open"})
    gone = db.query(Clan).filter(Clan.name == "Gone Already").one()
    client.post(f"/api/v1/crews/{gone.slug}/disband")

    _rider(db, "r2")
    _signed_in(client, db, "r2")
    client.post("/api/v1/crews", json={"name": "Still Here", "join_policy": "open"})
    here = db.query(Clan).filter(Clan.name == "Still Here").one()
    r = client.post(f"/api/v1/crews/{here.slug}/edit", json={"name": "Gone Already"})
    assert r.status_code != 500, "a name clash is an answer, not a crash"


def test_creation_can_be_switched_off(client, db):
    _set_crews(db, creation_open=False)
    _rider(db, "c1")
    _signed_in(client, db, "c1")
    r = client.post("/api/v1/crews", json={"name": "Too Late"})
    assert r.status_code == 403
    assert r.json()["detail"] == "creation_closed"


# --- joining ----------------------------------------------------------------------------

def test_a_full_crew_refuses_and_says_which_rule_it_is(client, db):
    _set_crews(db, max_members=1)
    _rider(db, "m1")
    _signed_in(client, db, "m1")
    client.post("/api/v1/crews", json={"name": "Room For One", "join_policy": "open"})
    slug = db.query(Clan).filter(Clan.name == "Room For One").one().slug

    _rider(db, "m2")
    _signed_in(client, db, "m2")
    r = client.post(f"/api/v1/crews/{slug}/join", json={})
    assert r.status_code == 403
    assert r.json()["detail"] == "crew_full"


def test_the_listing_carries_the_cap_so_a_row_can_say_full(client, db):
    r = client.get("/api/v1/crews")
    assert r.status_code == 200
    assert "max_members" in r.json(), "the join list cannot mark a crew full without this"


# --- /crews/me, which the panel renders from --------------------------------------------

def test_me_tells_the_panel_who_may_take_a_quiet_crew_over(client, db):
    """`can_claim` is the field the take-over button is gated on. It was fixed as a service
    function and never checked as the thing the browser reads."""
    from datetime import timedelta
    _rider(db, "q1")
    _signed_in(client, db, "q1")
    client.post("/api/v1/crews", json={"name": "Quiet Ones", "join_policy": "open"})
    clan = db.query(Clan).filter(Clan.name == "Quiet Ones").one()

    _rider(db, "q2")
    _signed_in(client, db, "q2")
    client.post(f"/api/v1/crews/{clan.slug}/join", json={})

    lead = (db.query(ClanMember)
            .filter(ClanMember.clan_id == clan.clan_id, ClanMember.role == "leader").one())
    lead.last_seen = utcnow() - timedelta(days=crews.IDLE_LEADER_DAYS + 3)
    db.commit()

    me = client.get("/api/v1/crews/me").json()
    assert me["leader_stale"] is True
    assert me["can_claim"] is True

    _rider(db, "q3")
    _signed_in(client, db, "q3")
    client.post(f"/api/v1/crews/{clan.slug}/join", json={})
    me3 = client.get("/api/v1/crews/me").json()
    assert me3.get("can_claim") is False, "only the longest-serving member is offered it"


def test_a_declined_rider_is_told_once(client, db):
    """Accepted or refused, a request used to have no answer at all: the panel just went back
    to the join list, which is also what cancelling your own request looks like."""
    _rider(db, "d1")
    _sess = _signed_in(client, db, "d1")
    client.post("/api/v1/crews", json={"name": "Picky", "join_policy": "approval"})
    clan = db.query(Clan).filter(Clan.name == "Picky").one()
    leader = _sess

    _rider(db, "d2")
    _sess = _signed_in(client, db, "d2")
    assert client.post(f"/api/v1/crews/{clan.slug}/join", json={}).status_code == 200
    asker = _sess

    client.cookies.clear()
    client.cookies.set(pairing.COOKIE, leader)
    r = client.post(f"/api/v1/crews/{clan.slug}/decide",
                    json={"store_id": HANDLE("d2"), "accept": False})
    assert r.status_code == 200, r.text

    client.cookies.clear()
    client.cookies.set(pairing.COOKIE, asker)
    first = client.get("/api/v1/crews/me").json()
    assert first.get("declined_by") == "Picky"
    # GET is idempotent. It used to retire the notice as it reported it, which is only safe
    # when exactly one caller ever makes it -- and the panel makes three per load, two of them
    # 3ms apart. The first spent the news and the render that reached the screen saw nothing,
    # so a rider was never told they had been turned down. A reviewer polled for three seconds
    # and never saw the card.
    again = client.get("/api/v1/crews/me").json()
    assert again.get("declined_by") == "Picky", "a GET must not spend the notice"
    third = client.get("/api/v1/crews/me").json()
    assert third.get("declined_by") == "Picky", "however many times it is fetched"

    # The panel says when it has been shown, and THEN it is spent.
    ack = client.post("/api/v1/crews/notices/seen", json={"kind": "declined"})
    assert ack.status_code == 200 and ack.json()["spent"] is True, ack.text
    after = client.get("/api/v1/crews/me").json()
    assert after.get("declined_by") is None, "news once, not for ever"
    # Idempotent too, so a repaint or a retried request costs nothing.
    assert client.post("/api/v1/crews/notices/seen",
                       json={"kind": "declined"}).json()["spent"] is False
    assert client.post("/api/v1/crews/notices/seen",
                       json={"kind": "nonsense"}).status_code == 400


def test_being_turned_down_costs_no_cooldown(client, db):
    _rider(db, "n1")
    _sess = _signed_in(client, db, "n1")
    client.post("/api/v1/crews", json={"name": "No Thanks", "join_policy": "approval"})
    clan = db.query(Clan).filter(Clan.name == "No Thanks").one()
    leader = _sess

    _rider(db, "n2")
    _sess = _signed_in(client, db, "n2")
    client.post(f"/api/v1/crews/{clan.slug}/join", json={})

    client.cookies.clear()
    client.cookies.set(pairing.COOKIE, leader)
    client.post(f"/api/v1/crews/{clan.slug}/decide", json={"store_id": HANDLE("n2"), "accept": False})
    assert crews.cooldown_until(db, "n2") is None, (
        "a request that was never accepted is not a crew you walked out of")


# --- the redraw clock --------------------------------------------------------------------

def test_the_panel_is_told_how_long_between_redraws(client, db):
    # Both of these ask what the panel promises with NOTHING owed, and neither used to say
    # so. The mark lives in the process, so any earlier test that founds a crew or lands a
    # ride now leaves it set -- and a set mark makes the honest answer `FRESH_GAP_S`, which
    # is the whole point of `test_the_countdown_tells_the_truth_once_a_rebuild_is_owed`
    # two files over. Stating the precondition is the fix; the endpoint is right.
    territory.claim_dirty()
    r = client.get("/api/v1/crews/drawn")
    assert r.status_code == 200
    body = r.json()
    assert body["every"] >= 3600, "never shorter than the rebuild's own floor"
    assert body["drawn_s_ago"] is None or body["drawn_s_ago"] >= 0


def test_the_redraw_promise_follows_the_retention_cadence(client, db):
    """The rebuild rides the retention loop, so with retention set slower than an hour the
    panel used to promise a redraw the server had no intention of making."""
    territory.claim_dirty()                  # nothing owed; see the test above
    ret = settings.get_retention(db)
    settings.set_retention(db, days=ret["days"], disk_floor_gb=ret["disk_floor_gb"],
                           interval_s=86400)
    assert client.get("/api/v1/crews/drawn").json()["every"] == 86400


# --- the lifecycle over the wire ---------------------------------------------------------

def test_rejoining_a_crew_over_http_is_not_a_500(client, db):
    """Reviewer-found, probed against the real endpoints: join, leave, join again used to be
    a permanent 500 that the client rendered as "That didn't work"."""
    _set_crews(db, cooldown_days=0)
    _rider(db, "w1")
    _signed_in(client, db, "w1")
    client.post("/api/v1/crews", json={"name": "In And Out", "join_policy": "open"})
    slug = db.query(Clan).filter(Clan.name == "In And Out").one().slug

    _rider(db, "w2")
    _signed_in(client, db, "w2")
    assert client.post(f"/api/v1/crews/{slug}/join", json={}).status_code == 200
    assert client.post("/api/v1/crews/leave", json={}).status_code == 200
    r = client.post(f"/api/v1/crews/{slug}/join", json={})
    assert r.status_code == 200, f"rejoining must work: {r.status_code} {r.text[:200]}"


def test_no_response_ever_shows_a_crews_retirement_tag(client, db):
    """`_retire` frees a folded crew's name by moving it out of the way, which means the tag
    must never reach a rider. It did, on the targets lookup and on /territory/at."""
    _rider(db, "lk1")
    _signed_in(client, db, "lk1")
    client.post("/api/v1/crews", json={"name": "Leaky", "join_policy": "open"})
    slug = db.query(Clan).filter(Clan.name == "Leaky").one().slug
    client.post(f"/api/v1/crews/{slug}/disband")

    for path in ("/api/v1/crews", "/api/v1/crews/me",
                 "/api/v1/territory/at?lat=59.9&lon=10.75"):
        r = client.get(path)
        assert "(folded" not in r.text, f"{path} leaks the retirement tag: {r.text[:200]}"


def test_the_emblem_route_is_shut_when_crews_are_off(client, db):
    """It was the one crew route that answered with the mode switched off, against an admin
    screen that says every one of them 404s."""
    _rider(db, "em1")
    _signed_in(client, db, "em1")
    client.post("/api/v1/crews", json={"name": "Badge", "join_policy": "open"})
    slug = db.query(Clan).filter(Clan.name == "Badge").one().slug
    assert client.get(f"/api/v1/crews/{slug}/emblem").status_code == 200
    _set_crews(db, enabled=False)
    assert client.get(f"/api/v1/crews/{slug}/emblem").status_code == 404


def test_a_rider_is_told_their_crew_folded(client, db):
    _rider(db, "fd1")
    _signed_in(client, db, "fd1")
    client.post("/api/v1/crews", json={"name": "Here Today", "join_policy": "open"})
    clan = db.query(Clan).filter(Clan.name == "Here Today").one()
    leader = client.cookies.get(pairing.COOKIE)

    _rider(db, "fd2")
    member = _signed_in(client, db, "fd2")
    client.post(f"/api/v1/crews/{clan.slug}/join", json={})

    client.cookies.clear()
    client.cookies.set(pairing.COOKIE, leader)
    assert client.post(f"/api/v1/crews/{clan.slug}/disband").status_code == 200

    client.cookies.clear()
    client.cookies.set(pairing.COOKIE, member)
    me = client.get("/api/v1/crews/me").json()
    assert me.get("folded") == "Here Today"
    # Read, not spent -- the panel's three concurrent `/crews/me` calls must all see it.
    assert client.get("/api/v1/crews/me").json().get("folded") == "Here Today"
    assert client.post("/api/v1/crews/notices/seen", json={"kind": "folded"}).json()["spent"]
    assert client.get("/api/v1/crews/me").json().get("folded") is None


def test_a_roster_never_publishes_a_riders_store_id(client, db):
    """A store_id is the only thing `POST /pair/confirm` needs, so printing one into a
    leader's panel hands them a session as that rider. A reviewer did exactly that and left
    the victim's crew for them. `Rider.public_id` exists for this and is what every other
    public surface uses."""
    _rider(db, "boss")
    # conftest pins public_id to store_id so board assertions read well, which would hide the
    # very thing this test is for. These two get real handles.
    for sid, h in (("boss", "pub-boss-9f2a"), ("victim", "pub-victim-4c81")):
        r = db.query(Rider).filter(Rider.store_id == sid).first()
        if r is not None:
            r.public_id = h
    db.commit()
    _signed_in(client, db, "boss")
    client.post("/api/v1/crews", json={"name": "The Firm", "join_policy": "open"})
    clan = db.query(Clan).filter(Clan.name == "The Firm").one()
    leader = client.cookies.get(pairing.COOKIE)

    _rider(db, "victim")
    v = db.query(Rider).filter(Rider.store_id == "victim").one()
    v.public_id = "pub-victim-4c81"
    db.commit()
    _signed_in(client, db, "victim")
    client.post(f"/api/v1/crews/{clan.slug}/join", json={})

    client.cookies.clear()
    client.cookies.set(pairing.COOKIE, leader)
    me = client.get("/api/v1/crews/me").json()
    ids = [m["store_id"] for m in me["roster"]]
    assert ids, "the roster has to list somebody"
    assert "victim" not in ids and "boss" not in ids, (
        f"a real store_id reached the panel: {ids}")

    # and the published handle is useless for minting a session
    with pytest.raises(pairing.PairError):
        p = pairing.start(db, purpose="rider")
        pairing.confirm(db, p["code"], ids[0])


def test_the_published_handle_still_addresses_the_right_rider(client, db):
    _rider(db, "cap")
    _signed_in(client, db, "cap")
    client.post("/api/v1/crews", json={"name": "Handles", "join_policy": "open"})
    clan = db.query(Clan).filter(Clan.name == "Handles").one()
    leader = client.cookies.get(pairing.COOKIE)

    _rider(db, "crew")
    _signed_in(client, db, "crew")
    client.post(f"/api/v1/crews/{clan.slug}/join", json={})

    client.cookies.clear()
    client.cookies.set(pairing.COOKIE, leader)
    handle = db.query(Rider).filter(Rider.store_id == "crew").one().public_id
    r = client.post(f"/api/v1/crews/{clan.slug}/role",
                    json={"store_id": handle, "role": "officer"})
    assert r.status_code == 200, r.text
    assert crews.membership(db, "crew").role == "officer"


def test_no_endpoint_hands_the_browser_a_store_id(client, db):
    """`pair/confirm` treats a store_id as proof of identity, so any readable copy of one is a
    bearer token -- and unlike the session cookie it is permanent, cannot be made HttpOnly,
    and survives `revoke_all`, which is the documented answer to a lost phone. The pairing
    module's own docstring is the specification being guarded here: the browser "never sees
    it, never asks for it, and cannot make one up".

    Both of these printed it into their JSON body beside the cookie that was carefully kept
    out of reach, and a reviewer replayed one into a brand-new session.
    """
    _rider(db, "leaky")
    p = pairing.start(db, purpose="rider")
    pairing.confirm(db, p["code"], "leaky")
    # By value, not by substring: the test handle is "h-leaky", so a substring check would
    # fire on the very field that is meant to be published.
    def _values(o):
        if isinstance(o, dict):
            for v in o.values():
                yield from _values(v)
        elif isinstance(o, list):
            for v in o:
                yield from _values(v)
        else:
            yield o

    poll = client.get("/api/v1/pair/poll", params={"token": p["token"]})
    assert poll.status_code == 200, poll.text
    assert "leaky" not in list(_values(poll.json())), f"the poll body leaks it: {poll.text}"

    me = client.get("/api/v1/crews/me")
    assert me.status_code == 200, me.text
    assert "leaky" not in list(_values(me.json())), f"/crews/me leaks it: {me.text}"
    assert me.json().get("handle") == HANDLE("leaky"), "the panel still needs its own name"

    # And the value it does publish is not a key to anything.
    p2 = pairing.start(db, purpose="rider")
    with pytest.raises(pairing.PairError):
        pairing.confirm(db, p2["code"], me.json()["handle"])


def test_an_officer_is_not_offered_buttons_aimed_at_themselves(client, db):
    """The roles list had a Remove and a Stand down on every non-leader row including the
    reader's own: Remove answered 400 on every press, and Stand down worked -- it stripped the
    clicker's own powers and took the roster panel with it. The panel can only tell its own
    row apart if the payload says who is reading it."""
    _rider(db, "of1")
    _signed_in(client, db, "of1")
    client.post("/api/v1/crews", json={"name": "Chain Of Command", "join_policy": "open"})
    clan = db.query(Clan).filter(Clan.name == "Chain Of Command").one()

    _rider(db, "of2")
    _signed_in(client, db, "of2")
    client.post(f"/api/v1/crews/{clan.slug}/join", json={})

    # An officer, because that is who gets the roster panel and therefore the buttons.
    _signed_in(client, db, "of1")
    r = client.post(f"/api/v1/crews/{clan.slug}/role",
                    json={"store_id": HANDLE("of2"), "role": "officer"})
    assert r.status_code == 200, r.text

    _signed_in(client, db, "of2")
    me = client.get("/api/v1/crews/me").json()
    assert me["handle"] == HANDLE("of2")
    assert me["role"] == "officer"
    mine = [x for x in me["roster"] if x["store_id"] == me["handle"]]
    assert len(mine) == 1, "the reader has to be findable in their own roster"


def test_an_admin_pass_is_refused_at_the_rider_door(client, db):
    """The strip that keeps `store_id` out of the poll body sat inside the branch that mints a
    rider session. An admin pairing returns no session, so it fell straight past -- and the
    public, unauthenticated rider route answered with the raw store_id and consumed the
    pairing doing it."""
    _rider(db, "chief2")
    p = pairing.start(db, purpose="admin")
    pairing.confirm(db, p["code"], "chief2")
    r = client.get("/api/v1/pair/poll", params={"token": p["token"]})
    assert r.status_code == 410, r.text
    assert "chief2" not in r.text


def test_a_handle_that_echoes_the_store_id_is_replaced(client, db):
    """A handle has one job: to be publishable where the store_id is not. A row whose handle
    contains the store_id fails that job while looking fine, and a reviewer found such a row
    and rode it to a working session -- read the handle, strip the prefix, confirm a pairing.
    Both minters make random hex, so a row like that can only come from something else."""
    from web.crews_api import _handle
    _rider(db, "echo")
    r = db.query(Rider).filter(Rider.store_id == "echo").one()
    r.public_id = "h-echo"          # the shape the reviewer found in the wild
    db.commit()

    h = _handle(db, "echo")
    assert "echo" not in h, f"the handle still gives the store_id away: {h}"
    db.refresh(r)
    assert r.public_id == h, "and the row is fixed, not just the answer"


def test_the_panel_routes_refuse_to_be_cached(client, db):
    """Both answers depend on a cookie. `/crews/me` carries the rider's handle, their crew's
    invite code, the roster, who is waiting and who was turned away; `/crews/{slug}` carries
    `targets`, which this module calls a crew's plan for its own week. `/territory` beside
    them is `public, max-age=60` because it is the same for everybody. A shared cache in front
    of these two would hand one rider another crew's panel."""
    _rider(db, "cc1")
    _signed_in(client, db, "cc1")
    r = client.post("/api/v1/crews", json={"name": "No Cache", "join_policy": "open"})
    assert r.status_code == 200, r.text
    clan = db.query(Clan).filter(Clan.name == "No Cache").one()

    for url in ("/api/v1/crews/me", f"/api/v1/crews/{clan.slug}"):
        res = client.get(url)
        assert res.status_code == 200, res.text
        cc = res.headers.get("cache-control", "")
        assert "no-store" in cc and "private" in cc, f"{url} -> {cc!r}"
        assert "Cookie" in res.headers.get("vary", ""), f"{url} vary: {res.headers.get('vary')!r}"


@pytest.mark.parametrize("polluted", [
    "h-mate",          # contains its own store_id: the shape found in the wild
    "mate",            # IS its own store_id
    "chief3",          # is ANOTHER rider's store_id
    "MATE",            # a case variant of its own
    "not-hex-at-all",
    "0123456789abcde",   # fifteen hex: nearly right is not right
])
def test_a_handle_that_is_not_shaped_like_a_handle_is_replaced(client, db, polluted):
    """Both minters produce sixteen hex characters, so anything else came from somewhere this
    code does not control. The first guard asked only whether the handle contained its own
    store_id, which is narrower than that, and a reviewer got past it twice: a handle equal to
    another rider's store_id, and a case variant of its own. Both were published on a browser
    route and both minted a working session."""
    from web.crews_api import _handle
    _rider(db, "mate")
    row = db.query(Rider).filter(Rider.store_id == "mate").one()
    row.public_id = polluted
    db.commit()

    h = _handle(db, "mate")
    assert re.fullmatch(r"[0-9a-f]{16}", h), f"published a handle shaped {h!r}"
    db.refresh(row)
    assert row.public_id == h, "the row is repaired, not just the answer"

    # The published handle is not a key to anything. (The polluted VALUE may still be, when it
    # happens to be a real store_id -- that is what a store_id is for. What matters is that it
    # is no longer handed to a browser.)
    me = client.get("/api/v1/crews/me")
    assert polluted not in me.text or polluted == h

    p = pairing.start(db, purpose="rider")
    with pytest.raises(pairing.PairError):
        pairing.confirm(db, p["code"], h)


def test_no_roster_row_hands_out_a_guessable_handle(client, db):
    """`_handle` guards the reader's own handle; `_hd` publishes everybody else's -- the whole
    roster, every pending request and every refusal -- and skipped the containment check. A
    reviewer read a polluted handle out of a leader's own roster, stripped the prefix and
    minted a working session as that rider. The guard had been added to the one place that
    needed it least."""
    _rider(db, "chief3")
    _signed_in(client, db, "chief3")
    r = client.post("/api/v1/crews", json={"name": "Open Doors", "join_policy": "open"})
    assert r.status_code == 200, r.text
    clan = db.query(Clan).filter(Clan.name == "Open Doors").one()

    _rider(db, "mate")
    _signed_in(client, db, "mate")
    client.post(f"/api/v1/crews/{clan.slug}/join", json={})

    # a row written by something that did not go through either minter
    row = db.query(Rider).filter(Rider.store_id == "mate").one()
    row.public_id = "h-mate"
    db.commit()

    _signed_in(client, db, "chief3")
    me = client.get("/api/v1/crews/me").json()
    published = [x["store_id"] for x in me.get("roster", [])]
    assert published, "the leader should see a roster"
    for h in published:
        assert "mate" not in h and "chief3" not in h, f"roster hands out {h}"
    db.refresh(row)
    assert "mate" not in (row.public_id or ""), "and the row is repaired, not just the answer"


def test_an_admin_pass_is_refused_without_being_spent(client, db):
    """Refusing the admin pass after `poll` had already deleted the token closed the leak but
    still burned the pairing: an admin who polled the wrong screen once had to start over, and
    the second attempt said "unknown" instead of saying why."""
    _rider(db, "chief4")
    p = pairing.start(db, purpose="admin")
    pairing.confirm(db, p["code"], "chief4")

    first = client.get("/api/v1/pair/poll", params={"token": p["token"]})
    assert first.status_code == 410, first.text
    assert "chief4" not in first.text
    assert "wrong_screen" in first.text

    again = client.get("/api/v1/pair/poll", params={"token": p["token"]})
    assert again.status_code == 410
    assert "wrong_screen" in again.text, "the pairing survives, and still says why"


def test_no_public_surface_publishes_a_handle_that_is_not_one(db):
    """The shape guard was at the two crews call sites, which is where a reviewer had attacked
    the round before. They walked round it: the public mileage board and the crew contributors
    list both published a polluted row verbatim to an anonymous caller, and stripping a prefix
    off a leaderboard id was enough to pair as that rider and act as them.

    Guarding the door somebody knocked on is not guarding the house, so the rule lives beside
    the minter now and every reader asks it.
    """
    from models import publishable_handle
    from services import stats, territory

    _rider(db, "pub1")
    row = db.query(Rider).filter(Rider.store_id == "pub1").one()
    row.public_id = "h-pub1"                    # the shape found in the wild
    db.commit()

    brief = stats._rider_brief(db, "pub1")
    assert brief["id"] is None or publishable_handle(brief["id"]), brief

    c = crews.create(db, "pub1", "Public Eyes")
    for row_ in territory.contributors(db, c.clan_id):
        assert row_["id"] is None or publishable_handle(row_["id"]), row_


def test_a_malformed_handle_is_repaired_at_startup_not_on_first_read(db):
    """`backfill_public_ids` only ever repaired NULL or empty, so a malformed row survived
    every restart and waited for whichever route read it first. That is how one polluted row
    stayed polluted while four call sites each decided separately what to do about it."""
    from database import backfill_public_ids
    from models import publishable_handle

    _rider(db, "stale1")
    row = db.query(Rider).filter(Rider.store_id == "stale1").one()
    row.public_id = "h-stale1"
    db.commit()

    assert backfill_public_ids() >= 1
    db.expire_all()
    fixed = db.query(Rider).filter(Rider.store_id == "stale1").one().public_id
    assert publishable_handle(fixed), fixed
    assert "stale1" not in fixed


def test_a_declines_row_does_not_offer_a_button_a_full_crew_will_refuse(client, db):
    """Three gates stop `decide(accept=True)`; the row modelled two of them.

    A reviewer measured `free` and `why` against the gates the endpoint actually enforces over
    nine shapes and found them right -- for the two it knew about. The third, `crew_full`, was
    not in the list: a leader whose crew was at its cap was still offered "Let them in", and
    pressing it got an error about their own crew. Worse without its own wording, `why` would
    fall through to "in another crew now" about a rider who had joined nobody, which is the
    exact failure `why` exists to stop.
    """
    _set_crews(db, max_members=2, cooldown_days=7)
    _rider(db, "lead", "Leader")
    _signed_in(client, db, "lead")
    client.post("/api/v1/crews", json={"name": "Two Seats", "join_policy": "approval"})
    slug = db.query(Clan).filter(Clan.name == "Two Seats").one().slug

    # somebody asks, and is turned down
    _rider(db, "spare", "Spare")
    _signed_in(client, db, "spare")
    assert client.post(f"/api/v1/crews/{slug}/join", json={}).status_code == 200
    _signed_in(client, db, "lead")
    assert client.post(f"/api/v1/crews/{slug}/decide",
                       json={"store_id": HANDLE("spare"), "accept": False}
                       ).status_code == 200

    # with a seat free, the row offers to reconsider
    me = client.get("/api/v1/crews/me").json()
    row = next(d for d in me["declined"] if d["name"] == "Spare")
    assert row["free"] is True and row["why"] is None, row

    # fill the second seat, and the offer has to go -- with a reason that is true
    _rider(db, "filler", "Filler")
    _signed_in(client, db, "filler")
    client.post(f"/api/v1/crews/{slug}/join", json={})
    _signed_in(client, db, "lead")
    client.post(f"/api/v1/crews/{slug}/decide",
                json={"store_id": HANDLE("filler"), "accept": True})

    me = client.get("/api/v1/crews/me").json()
    row = next(d for d in me["declined"] if d["name"] == "Spare")
    assert row["free"] is False, "the crew is full and the row still offers to let them in"
    assert row["why"] == "full", (
        f"the row would read 'in another crew now' about a rider who joined nobody: {row}")


def test_the_panel_costs_the_same_number_of_queries_whatever_the_crew_holds(client, db):
    """The N+1 has been taken out of this endpoint twice and measured by reviewers twice.

    Both times it was a list the panel walks -- the roster, then the declines -- asking one
    question per row. Nothing has ever held the line, and a defect fixed twice with no test is
    a defect that comes back. The number itself is not the point and is not asserted; what is
    asserted is that it does not MOVE when the crew gets bigger.
    """
    from sqlalchemy import event

    _set_crews(db, max_members=0)
    _rider(db, "lead", "Leader")
    _signed_in(client, db, "lead")
    client.post("/api/v1/crews", json={"name": "Counting House", "join_policy": "approval"})
    slug = db.query(Clan).filter(Clan.name == "Counting House").one().slug

    def grow(n, tag):
        """n more members, n more waiting, n more turned away."""
        for i in range(n):
            for role in ("in", "wait", "no"):
                sid = f"{tag}-{role}-{i}"
                _rider(db, sid, f"{tag}{role}{i}")
                _signed_in(client, db, sid)
                client.post(f"/api/v1/crews/{slug}/join", json={})
                if role != "wait":
                    _signed_in(client, db, "lead")
                    client.post(f"/api/v1/crews/{slug}/decide",
                                json={"store_id": HANDLE(sid), "accept": role == "in"})
        _signed_in(client, db, "lead")

    def count():
        from database import engine
        seen = []
        def before(conn, cur, statement, params, ctx, many):
            # The app's background loops (territory freshness, retention, the recap) share
            # this engine and can fire mid-request on a loaded machine: those are not the
            # panel's statements, and counting them made this fail only in a full run.
            import traceback
            if any(f.name in ("_territory_fresh_once", "_retention_once", "run_daily_if_due")
                   for f in traceback.extract_stack()):
                return
            seen.append(statement)
        event.listen(engine, "before_cursor_execute", before)
        try:
            r = client.get("/api/v1/crews/me")
            assert r.status_code == 200, r.text
            return len(seen)
        finally:
            event.remove(engine, "before_cursor_execute", before)

    grow(2, "a")
    small = count()
    grow(6, "b")
    large = count()

    me = client.get("/api/v1/crews/me").json()
    assert me["crew"]["members"] >= 8 and len(me["roster"]) >= 8 and len(me["declined"]) >= 8, (
        "the crew did not actually grow, so this proves nothing")
    assert small == large, (
        f"the panel cost {small} statements with a small crew and {large} with a crew four "
        f"times the size: something in it is asking one question per row again")


def test_the_drawn_qr_is_the_same_code_as_the_picture_of_it(db):
    """The panel draws the modules now instead of scaling a PNG, so the two have to agree.

    A prettier QR that encodes something else, or nothing, is worse than the bitmap it
    replaced -- and the only person who would find out is a rider holding a phone up at it.
    """
    import qrcode
    from services import pairing
    url = "https://eucstats.ried.no/p/ABC123"
    ref = qrcode.QRCode(box_size=6, border=2)
    ref.add_data(url)
    ref.make(fit=True)
    expected = ["".join("1" if c else "0" for c in row) for row in ref.get_matrix()]
    assert pairing.qr_rows(url) == expected

    # and the quiet zone travels with it: a QR without its border is one readers refuse
    rows = pairing.qr_rows(url)
    assert set(rows[0]) == {"0"} and set(rows[-1]) == {"0"}, "no quiet zone at top or bottom"
    assert all(r[0] == "0" and r[-1] == "0" for r in rows), "no quiet zone at the sides"


def test_pair_start_sends_both_forms(client, db):
    """The modules for a panel that can draw them, the PNG for anything that cannot."""
    r = client.post("/api/v1/pair/start")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body.get("qr"), "the PNG fallback is gone"
    rows = body.get("qr_rows")
    assert rows and len(rows) == len(rows[0]), "the matrix is missing or not square"


def test_a_crew_cannot_rename_itself_to_a_reserved_name(client, db):
    """`create` had this gate and `/edit` did not, so founding a crew called `admin` was
    blocked and renaming one TO `admin` was not.

    The rename path's own comment already recorded renaming as a way into impersonation --
    "found `Nordlys Collective`, then rename it to the capitalisation of the crew you want to
    be mistaken for" -- and the reserved-name gate still went on the other door only. A
    reviewer renamed the top crew on the board to `admin`, confirmed it through the API, and
    did the same with `support`.

    Both doors, in one test, so neither can be fixed without the other.
    """
    _rider(db, "rsv")
    _signed_in(client, db, "rsv")
    client.post("/api/v1/crews", json={"name": "Honest Crew", "join_policy": "open"})
    mine = db.query(Clan).filter(Clan.name == "Honest Crew").one()

    for bad in ("admin", "Support", "  EUCSTATS  "):
        r = client.post(f"/api/v1/crews/{mine.slug}/edit", json={"name": bad})
        assert r.status_code == 400, f"{bad!r} was accepted as a rename: {r.text}"
        assert "reserved" in r.text.lower(), r.text
        db.refresh(mine)
        assert mine.name == "Honest Crew", f"{bad!r} reached the database"

    # and a name a rider would actually want still goes through
    r = client.post(f"/api/v1/crews/{mine.slug}/edit", json={"name": "Support Crew Oslo"})
    assert r.status_code == 200, r.text
    db.refresh(mine)
    assert mine.name == "Support Crew Oslo"


# --- the invitation, as the panel receives it ----------------------------------------------
# This is the half I cannot look at: the invite row only renders for a signed-in leader, which
# a browser session on a dev box does not have. Erwin saw two invitations on an APPROVAL crew
# -- a permanent key AND a rotating code, neither of which that crew needs, since anybody can
# ask to join from its public page. The payload is where that shape is decided.

def test_an_approval_crew_is_invited_by_its_own_page(client, db):
    _rider(db, "iv1")
    _signed_in(client, db, "iv1")
    client.post("/api/v1/crews", json={"name": "Knock First", "join_policy": "approval"})
    crew = client.get("/api/v1/crews/me").json()["crew"]
    assert crew["invite_url"].endswith("/c/knock-first"), crew["invite_url"]
    assert "?" not in crew["invite_url"], "nothing secret rides along: there is no door"
    assert "invite_code" not in crew, (
        "an approval crew showed a code, which opens nothing it does not already open")


def test_an_open_crew_is_invited_by_its_own_page(client, db):
    _rider(db, "iv2")
    _signed_in(client, db, "iv2")
    client.post("/api/v1/crews", json={"name": "Walk In", "join_policy": "open"})
    crew = client.get("/api/v1/crews/me").json()["crew"]
    assert crew["invite_url"].endswith("/c/walk-in")
    assert "invite_code" not in crew


def test_an_invite_only_crew_carries_its_code_in_the_link(client, db):
    _rider(db, "iv3")
    _signed_in(client, db, "iv3")
    client.post("/api/v1/crews", json={"name": "Locked Door", "join_policy": "invite"})
    crew = client.get("/api/v1/crews/me").json()["crew"]
    code = crew["invite_code"]
    assert crew["invite_url"].endswith("/c/locked-door?i=" + code), crew["invite_url"]


def test_there_is_only_ever_one_secret_in_the_payload(client, db):
    """The mess, in one assertion: no second token beside the code."""
    _rider(db, "iv4")
    _signed_in(client, db, "iv4")
    client.post("/api/v1/crews", json={"name": "One Key", "join_policy": "invite"})
    crew = client.get("/api/v1/crews/me").json()["crew"]
    assert "invite_key" not in crew
    secrets = [v for k, v in crew.items() if k.startswith("invite") and k != "invite_qr"]
    assert crew["invite_code"] in crew["invite_url"]
    assert len(set(secrets)) == 2, (            # the code, and the url that contains it
        "more than one secret on a crew is what made this read as two invitations: %r" % secrets)


def test_the_public_page_accepts_the_code_in_a_link(client, db):
    """`/c/<slug>?i=<code>` has to carry it into the app, or a valid invitation asks its
    holder for a code they are already holding."""
    _rider(db, "iv5")
    _signed_in(client, db, "iv5")
    client.post("/api/v1/crews", json={"name": "Through The Link", "join_policy": "invite"})
    code = client.get("/api/v1/crews/me").json()["crew"]["invite_code"]
    client.cookies.clear()                      # a stranger with the link, not a member

    page = client.get("/c/through-the-link", params={"i": code}).text
    assert "code=" + code in page, "the code did not survive the hop into the app"

    wrong = client.get("/c/through-the-link", params={"i": "ZZZZZZZZ"}).text
    assert "code=" not in wrong, "a wrong code was reflected back into the page's own link"


def test_the_public_page_fills_its_template_once(client, db):
    """A crew's own words must reach its page as written.

    The template was filled with a chain of `.replace()`, so a description holding one of the
    later placeholders had it substituted again: `__QRSVG__` in a description became the QR
    code, `__ORIGIN__` the site's address. One pass over the template leaves what a crew
    typed alone, and the folded page no longer prints its unfilled `__INV__`.
    """
    _rider(db, "tpl1")
    db.add(Clan(clan_id="tpl", name="Plain Name", slug="plain-name", colour="#ff0000",
                pattern="solid", join_policy="open", created_by="tpl1",
                description="see __QRSVG__ at __ORIGIN__"))
    db.commit()
    page = client.get("/c/plain-name").text
    assert "see __QRSVG__ at __ORIGIN__" in page, "a placeholder in the description was filled"

    db.query(Clan).filter(Clan.clan_id == "tpl").update({"disbanded_at": utcnow()})
    db.commit()
    gone = client.get("/c/plain-name").text
    assert not re.search(r"__[A-Z0-9]+__", gone), "the folded page left a placeholder unfilled"

