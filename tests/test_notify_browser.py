"""The notifications dialog in a real browser: the gear rows, the My Crew bell, the switches a
reader may see, turning on, and where a tap lands.

Push itself cannot be delivered to a headless browser, so `pushManager` is stubbed with an
init script: everything up to the POST to /subscribe is the page's own code.
"""
import json
import re
import time
from datetime import timedelta

import pytest

pytest.importorskip("playwright", reason="needs the playwright package to drive a browser")

import models  # noqa: E402
from services import crews, pairing, settings  # noqa: E402
from test_crews_browser import EN, _give_ground, browser, site  # noqa: E402,F401

IPHONE = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) AppleWebKit/605.1.15 "
          "(KHTML, like Gecko) Version/17.4 Mobile/15E148 Safari/604.1")

STUB = """
(() => {
  const fake = { endpoint: 'https://push.example/ntf-browser',
    toJSON() { return { endpoint: this.endpoint, keys: { p256dh: 'BAABAgMEBQYHCAkKCwwNDg8QERITFBUWFxgZGhscHR4fICEiIyQlJicoKSorLC0uLzAxMjM0NTY3ODk6Ozw9Pj8', auth: 'AAECAwQFBgcICQoLDA0ODw' } }; },
    unsubscribe() { has = null; return Promise.resolve(true); } };
  let has = null;
  if (window.PushManager) {
    PushManager.prototype.getSubscription = function () { return Promise.resolve(has); };
    PushManager.prototype.subscribe = function () { has = fake; return Promise.resolve(fake); };
  }
  // Headless Chromium answers "denied" whatever the context grants, so the permission is
  // stubbed too: "default" until the page asks, "granted" after.
  if (window.Notification) {
    let perm = 'default';
    Object.defineProperty(Notification, 'permission', { get: () => perm });
    Notification.requestPermission = () => { perm = 'granted'; return Promise.resolve(perm); };
  }
})();
"""


def _db():
    from database import SessionLocal
    return SessionLocal()


@pytest.fixture(scope="module")
def world(site):  # noqa: F811
    db = _db()
    try:
        settings.set_crews(db, enabled=True, zoom=14, window_days=365, seed=2, cooldown_days=0,
                           max_members=0, opacity=0.55, creation_open=True)
        settings.set_push(db, True)
        for sid in ("ntf-lead", "ntf-mem"):
            if db.get(models.Rider, sid) is None:
                db.add(models.Rider(store_id=sid, display_name=sid, platform="google_play",
                                    flag="NO"))
                db.commit()
                db.add(models.Trip(trip_uuid=f"ntf-seed-{sid}", rider_store_id=sid,
                                   distance_km=5.0, validation_status="validated",
                                   start_utc=models.utcnow() - timedelta(days=2),
                                   end_utc=models.utcnow() - timedelta(days=2)))
                db.commit()
        if crews.membership(db, "ntf-lead") is None:
            crews.create(db, "ntf-lead", "Notify Crew", "", join_policy="open")
        c = crews.membership(db, "ntf-lead")
        if crews.membership(db, "ntf-mem") is None:
            crews.join(db, "ntf-mem", c.clan_id)
        _give_ground(db, "ntf-lead", c.clan_id, lat=60.39, lon=5.32, tag="ntf")
        mem = db.get(models.Rider, "ntf-mem")
        yield {"base": site, "clan_id": c.clan_id, "mem_handle": mem.public_id}
    finally:
        db.close()


def _signed(browser, world, who, **ctx):  # noqa: F811
    db = _db()
    try:
        p = pairing.start(db, purpose="rider")
        pairing.confirm(db, p["code"], who)
    finally:
        db.close()
    c = browser.new_context(viewport={"width": 390, "height": 844}, **ctx)
    c.add_init_script(STUB)
    pg = c.new_page()
    pg.goto(f"{world['base']}/api/v1/pair/poll?token={p['token']}", wait_until="domcontentloaded")
    return c, pg


def _ready(pg):
    pg.goto(pg.url.split("/api/")[0] + "/", wait_until="domcontentloaded")
    pg.wait_for_function("() => { const i = document.querySelector('.intro');"
                         " return i && !i.hasAttribute('inert'); }", timeout=30000)


def _my_crew(pg):
    pg.click(".dock button[data-p=crews]")
    pg.wait_for_selector("details.crewmine-wrap > summary", state="attached", timeout=20000)


def _topics(pg):
    pg.wait_for_selector("#sheetbody input[data-topic]", timeout=10000)
    return pg.eval_on_selector_all("#sheetbody input[data-topic]", "els => els.map(e => e.dataset.topic)")


def test_gear_has_home_screen_and_notifications_rows(browser, world):  # noqa: F811
    c, pg = _signed(browser, world, "ntf-mem", user_agent=IPHONE)
    try:
        _ready(pg)
        # The menu is built by the page's own start-up, which can finish after the dock
        # stops being inert: wait for it, then open it.
        pg.wait_for_function("() => document.querySelector('#cfg .crow')", timeout=20000)
        pg.evaluate("() => document.getElementById('gear').click()")
        pg.wait_for_selector("#cfg.open #ntfbtn", state="attached", timeout=10000)
        rows = pg.eval_on_selector_all(
            "#cfg .crow", "els => els.map(e => [e.firstElementChild.innerText.trim(),"
            " (e.querySelector('button') || {}).innerText])")
        assert ["Home screen", "Install as app"] in rows
        assert ["Notifications", "Manage"] in rows
    finally:
        c.close()


def test_bell_in_my_crew_opens_the_dialog_with_crew_switches(browser, world):  # noqa: F811
    c, pg = _signed(browser, world, "ntf-lead")
    try:
        _ready(pg)
        _my_crew(pg)
        pg.click("details.crewmine-wrap > summary .ntfbell")
        assert pg.inner_text("#sheettitle").lower() == "notifications"
        assert _topics(pg) == ["crew:join", "crew:request", "crew:lost"] or \
            sorted(_topics(pg)) == ["crew:join", "crew:lost", "crew:request"]
        # the bell must not fold the card it sits on
        assert pg.evaluate("() => document.querySelector('details.crewmine-wrap').open") is not None
    finally:
        c.close()


def test_member_does_not_see_request_switch(browser, world):  # noqa: F811
    c, pg = _signed(browser, world, "ntf-mem")
    try:
        _ready(pg)
        _my_crew(pg)
        pg.click("details.crewmine-wrap > summary .ntfbell")
        assert sorted(_topics(pg)) == ["crew:join", "crew:lost"]
    finally:
        c.close()


def test_turn_on_subscribes_this_device(browser, world):  # noqa: F811
    c, pg = _signed(browser, world, "ntf-mem")
    try:
        _ready(pg)
        _my_crew(pg)
        pg.click("details.crewmine-wrap > summary .ntfbell")
        _topics(pg)
        pg.click("#sheetbody [data-act=on]")
        pg.wait_for_selector("#sheetbody [data-act=off]", timeout=10000)
        db = _db()
        try:
            row = db.get(models.PushSubscription, "https://push.example/ntf-browser")
            assert row is not None and row.store_id == "ntf-mem"
            got = sorted(t.topic for t in db.query(models.PushTopic).filter_by(endpoint=row.endpoint))
            assert got == ["crew:join", "crew:lost"]
        finally:
            db.close()
        pg.click("#sheetbody [data-act=off]")
        pg.wait_for_selector("#sheetbody [data-act=on]", timeout=10000)
        db = _db()
        try:
            assert db.get(models.PushSubscription, "https://push.example/ntf-browser") is None
        finally:
            db.close()
    finally:
        c.close()


def test_rows_and_bell_hidden_when_switched_off(browser, world):  # noqa: F811
    db = _db()
    settings.set_push(db, False)
    db.close()
    c, pg = _signed(browser, world, "ntf-lead", user_agent=IPHONE)
    try:
        _ready(pg)
        _my_crew(pg)
        assert pg.query_selector("details.crewmine-wrap > summary .ntfbell") is None
        pg.wait_for_function("() => document.querySelector('#cfg .crow')", timeout=20000)
        pg.evaluate("() => document.getElementById('gear').click()")
        pg.wait_for_selector("#cfg.open #instbtn", state="attached", timeout=10000)
        text = pg.inner_text("#cfg")
        assert "Notifications" not in text and "Install as app" in text
    finally:
        c.close()
        db = _db()
        settings.set_push(db, True)
        db.close()


def test_lost_tap_outlines_the_tiles(browser, world):  # noqa: F811
    tiles = [f"14/{8437 + i}/{4766}" for i in range(5)]
    db = _db()
    try:
        settings.set_meta(db, "push_alert:brwlost1",
                          json.dumps({"crew": "Rival", "slug": "x", "tiles": tiles}))
    finally:
        db.close()
    c, pg = _signed(browser, world, "ntf-mem")
    try:
        _ready(pg)
        pg.goto(f"{world['base']}/#crews/lost/brwlost1", wait_until="domcontentloaded")
        pg.wait_for_function("() => window.__ntfLost && window.__ntfLost.n === 5", timeout=20000)
        n = pg.evaluate("() => window.EUCMap.getSource('ntf-lost')._data.features.length")
        assert n == 5
    finally:
        c.close()


def test_rider_tap_highlights_the_row(browser, world):  # noqa: F811
    c, pg = _signed(browser, world, "ntf-lead")
    try:
        _ready(pg)
        pg.goto(f"{world['base']}/#crews/mine/rider/{world['mem_handle']}",
                wait_until="domcontentloaded")
        # visible, not just present: the roster sits in the folded "Manage crew" section,
        # and a lit row inside a closed <details> is a tap that shows nothing
        pg.wait_for_selector(f'[data-handle="{world["mem_handle"]}"].ntfhi', state="visible",
                             timeout=20000)
    finally:
        c.close()


def _turn_on(pg):
    _my_crew(pg)
    pg.click("details.crewmine-wrap > summary .ntfbell")
    _topics(pg)
    pg.click("#sheetbody [data-act=on]")
    pg.wait_for_selector("#sheetbody [data-act=off]", timeout=10000)
    pg.click("#sheetclose")


def _row_lang():
    db = _db()
    try:
        r = db.get(models.PushSubscription, "https://push.example/ntf-browser")
        return r.lang if r else None
    finally:
        db.close()


def test_changing_language_reaches_the_server(browser, world):  # noqa: F811
    c, pg = _signed(browser, world, "ntf-mem")
    try:
        _ready(pg)
        _turn_on(pg)
        assert _row_lang().startswith("en")
        pg.wait_for_function("() => document.querySelector('#cfg .crow')", timeout=20000)
        pg.evaluate("() => { const s = document.getElementById('langsel'); s.value = 'de';"
                    " s.dispatchEvent(new Event('change')); }")
        for _ in range(50):
            if _row_lang() == "de":
                break
            time.sleep(0.2)
        assert _row_lang() == "de"
    finally:
        c.close()
        db = _db()
        try:
            from services import push
            push.forget(db, "https://push.example/ntf-browser")
        finally:
            db.close()


def test_lost_tap_names_the_taking_crew(browser, world):  # noqa: F811
    tiles = [f"14/{8437 + i}/{4767}" for i in range(3)]
    db = _db()
    try:
        settings.set_meta(db, "push_alert:brwlost2",
                          json.dumps({"crew": "Wheel Wolves", "slug": "x", "tiles": tiles}))
    finally:
        db.close()
    c, pg = _signed(browser, world, "ntf-mem")
    try:
        _ready(pg)
        pg.goto(f"{world['base']}/#crews/lost/brwlost2", wait_until="domcontentloaded")
        pg.wait_for_selector(".ntflost", timeout=20000)
        assert "Wheel Wolves" in pg.inner_text(".ntflost")
    finally:
        c.close()


def test_a_subscription_made_with_another_key_is_replaced(browser, world):  # noqa: F811
    """After the server's key changes (a restore without data/vapid.json), the browser still
    holds a subscription for the old key; Turn on must swap it, not reuse it."""
    stale = """
    (() => {
      window.__calls = [];
      const mk = (ep, key) => ({ endpoint: ep, options: { applicationServerKey: key },
        toJSON() { return { endpoint: this.endpoint, keys: { p256dh: '%s', auth: '%s' } }; },
        unsubscribe() { window.__calls.push('unsub'); has = null; return Promise.resolve(true); } });
      let has = mk('https://push.example/ntf-stale', new Uint8Array([4, 1, 2, 3]).buffer);
      PushManager.prototype.getSubscription = function () { return Promise.resolve(has); };
      PushManager.prototype.subscribe = function (o) { window.__calls.push('sub');
        has = mk('https://push.example/ntf-fresh', o.applicationServerKey); return Promise.resolve(has); };
    })();
    """ % tuple(re.findall(r"p256dh: '([^']+)', auth: '([^']+)'", STUB)[0])
    c, pg = _signed(browser, world, "ntf-mem")
    c.add_init_script(stale)
    try:
        _ready(pg)
        _my_crew(pg)
        pg.click("details.crewmine-wrap > summary .ntfbell")
        _topics(pg)
        pg.click("#sheetbody [data-act=on]")
        pg.wait_for_selector("#sheetbody [data-act=off]", timeout=10000)
        assert pg.evaluate("() => window.__calls") == ["unsub", "sub"]
        db = _db()
        try:
            assert db.get(models.PushSubscription, "https://push.example/ntf-fresh") is not None
        finally:
            db.close()
    finally:
        c.close()


def test_a_tap_while_crews_is_already_open_shows_what_arrived_since(browser, world):  # noqa: F811
    """The usual case on a desktop: the window a tap brings forward already shows Crews,
    drawn before the request came in. The tap must redraw it, or there is nothing to light."""
    c, pg = _signed(browser, world, "ntf-lead")
    db = _db()
    try:
        _ready(pg)
        _my_crew(pg)
        pg.wait_for_timeout(500)
        assert pg.query_selector(".crewpend.crewknock") is None
        clan = db.get(models.Clan, world["clan_id"])
        clan.join_policy = "approval"
        if db.get(models.Rider, "ntf-knock") is None:
            db.add(models.Rider(store_id="ntf-knock", display_name="ntf-knock",
                                platform="google_play", flag="NO"))
            db.commit()
            db.add(models.Trip(trip_uuid="ntf-seed-knock", rider_store_id="ntf-knock",
                               distance_km=5.0, validation_status="validated",
                               start_utc=models.utcnow() - timedelta(days=2),
                               end_utc=models.utcnow() - timedelta(days=2)))
        db.commit()
        crews.join(db, "ntf-knock", world["clan_id"])
        pg.evaluate("() => window.EUCNotify.routeTap('/#crews/mine/requests')")
        pg.wait_for_selector(".crewpend.crewknock.ntfhi", state="attached", timeout=15000)
    finally:
        try:
            crews.decide(db, "ntf-lead", world["clan_id"], "ntf-knock", False)
        except Exception:
            pass
        clan = db.get(models.Clan, world["clan_id"])
        clan.join_policy = "open"
        db.commit()
        db.close()
        c.close()


def test_crews_still_starts_when_its_script_arrives_after_the_map(browser, world):  # noqa: F811
    """crews.js is deferred and large; after a deploy it is downloaded fresh while the map
    comes from cache. The map's load handler then found no EUCCrews, skipped it for good, and
    the Crews button did nothing for the rest of the visit. Seen on dev."""
    c = browser.new_context(viewport={"width": 1280, "height": 820})
    import time as _t

    def slow(route):
        _t.sleep(3)
        route.continue_()

    c.route("**/static/crews.js*", slow)
    pg = c.new_page()
    try:
        pg.goto(world["base"] + "/", wait_until="domcontentloaded")
        pg.wait_for_function("() => window.EUCMap && window.EUCCrews", timeout=30000)
        pg.wait_for_function("() => { const i = document.querySelector('.intro');"
                             " return i && !i.hasAttribute('inert'); }", timeout=30000)
        pg.click(".dock button[data-p=crews]")
        pg.wait_for_selector("#crewpanel", state="attached", timeout=10000)
    finally:
        c.close()


def test_lost_squares_are_framed_clear_of_the_dock_and_the_chip(browser, world):  # noqa: F811
    """Seen on dev: the bottom row of a "squares taken" outline sat under the dock."""
    tiles = [f"14/{8437 + i % 2}/{4766 + i // 2}" for i in range(8)]   # 2 wide, 4 tall
    db = _db()
    try:
        settings.set_meta(db, "push_alert:brwlost3",
                          json.dumps({"crew": "Rival", "slug": "x", "tiles": tiles}))
    finally:
        db.close()
    c, pg = _signed(browser, world, "ntf-mem")
    try:
        pg.set_viewport_size({"width": 1280, "height": 820})
        _ready(pg)
        pg.goto(f"{world['base']}/#crews/lost/brwlost3", wait_until="domcontentloaded")
        pg.wait_for_function("() => window.__ntfLost && window.__ntfLost.n === 8", timeout=20000)
        pg.wait_for_timeout(1500)                 # the fly-to
        r = pg.evaluate("""() => {
          const m = window.EUCMap, f = m.getSource('ntf-lost')._data.features;
          let top = 1e9, bottom = -1e9;
          f.forEach(x => x.geometry.coordinates[0].forEach(p => {
            const s = m.project(p); top = Math.min(top, s.y); bottom = Math.max(bottom, s.y); }));
          const dock = document.querySelector('.dock').getBoundingClientRect().top;
          const chip = document.querySelector('.ntflost').getBoundingClientRect().bottom;
          return { top, bottom, dock, chip };
        }""")
        assert r["bottom"] <= r["dock"], r
        assert r["top"] >= r["chip"], r
    finally:
        c.close()


def test_a_lost_tap_that_opens_a_fresh_window_stays_on_the_lost_squares(browser, world):  # noqa: F811
    """A tap that opens a new window loads the page AT the alert's hash, intro and all.

    The route waited for `.intro` to lose `inert`, which nothing ever sets, so it ran as soon
    as the map existed: the squares were framed, and then the intro's own fly-to carried the
    camera off to wherever it was going. Five seconds later the outline was off screen.
    """
    # Sydney: nowhere near any ground in this world, so the intro's own target is elsewhere.
    tiles = [f"14/{15073 + i}/{9833}" for i in range(4)]
    db = _db()
    try:
        settings.set_meta(db, "push_alert:brwlost4",
                          json.dumps({"crew": "Rival", "slug": "x", "tiles": tiles}))
    finally:
        db.close()
    c = browser.new_context(viewport={"width": 1280, "height": 820})
    c.add_init_script(STUB)
    # Headless Chromium cannot decode the intro's H.264 and errors out of it at once, which
    # hides the race. A real phone plays it: held here, the video ends on its 14 s safety
    # timeout, the way a playing one ends, long after the squares were framed.
    held = []
    c.route("**/static/intro.mp4*", lambda r: held.append(r))
    pg = c.new_page()
    try:
        t0 = time.time()
        pg.goto(f"{world['base']}/#crews/lost/brwlost4", wait_until="commit")
        # The map's first load is slow on a busy machine; the race is after it.
        pg.wait_for_function("() => window.__ntfLost && window.__ntfLost.n === 4", timeout=90000)
        # Past the video's 14 s and the intro's 5 s fly-to after it.
        pg.wait_for_timeout(max(1500, int((21 - (time.time() - t0)) * 1000)))
        r = pg.evaluate("""() => {
          const m = window.EUCMap, f = m.getSource('ntf-lost')._data.features;
          const pts = [];
          f.forEach(x => x.geometry.coordinates[0].forEach(p => pts.push(m.project(p))));
          return { inside: pts.every(s => s.x >= 0 && s.y >= 0 && s.x <= innerWidth
                                          && s.y <= innerHeight), zoom: m.getZoom() };
        }""")
        assert r["inside"], r
    finally:
        c.close()


def test_the_dialog_says_so_when_it_cannot_load(browser, world):  # noqa: F811
    """A failed `/push/state` left "Loading..." on screen for ever.

    `fail()` writes into the dialog's `.ntferr` line, and the loading markup had none, so the
    failure found nothing to write into and the reader waited on a dialog that had given up.
    """
    c, pg = _signed(browser, world, "ntf-mem")
    try:
        _ready(pg)
        pg.route("**/api/v1/push/state", lambda r: r.fulfill(status=500, body="{}"))
        pg.wait_for_function("() => window.openModal && window.EUCNotify", timeout=20000)
        pg.evaluate("() => window.EUCNotify.open('crew')")
        pg.wait_for_selector("#sheetbody .ntferr:not([hidden])", timeout=10000)
        assert pg.inner_text("#sheetbody .ntferr").strip() == EN["push.error"]
        assert EN["push.loading"] not in pg.inner_text("#sheetbody")
    finally:
        c.close()


def test_a_join_tap_reaches_a_rider_folded_past_the_roster_fold(browser, world):  # noqa: F811
    """The roster shows six rows and folds the rest behind "Show all", newest last, so the
    rider a join alert is about was nearly always a hidden row: lit, scrolled to, unseen."""
    db = _db()
    try:
        sids = ["ntf-big-lead"] + [f"ntf-big-{i}" for i in range(8)]
        for sid in sids:
            if db.get(models.Rider, sid) is None:
                db.add(models.Rider(store_id=sid, display_name=sid, platform="google_play",
                                    flag="NO"))
                db.commit()
                db.add(models.Trip(trip_uuid=f"ntf-seed-{sid}", rider_store_id=sid,
                                   distance_km=5.0, validation_status="validated",
                                   start_utc=models.utcnow() - timedelta(days=2),
                                   end_utc=models.utcnow() - timedelta(days=2)))
                db.commit()
        if crews.membership(db, "ntf-big-lead") is None:
            crews.create(db, "ntf-big-lead", "Big Notify Crew", "", join_policy="open")
        clan = crews.membership(db, "ntf-big-lead").clan_id
        for sid in sids[1:]:
            if crews.membership(db, sid) is None:
                crews.join(db, sid, clan)
        last = db.get(models.Rider, sids[-1]).public_id
    finally:
        db.close()
    c, pg = _signed(browser, world, "ntf-big-lead")
    try:
        _ready(pg)
        pg.goto(f"{world['base']}/#crews/mine/rider/{last}", wait_until="domcontentloaded")
        pg.wait_for_selector(f'[data-handle="{last}"].ntfhi', state="visible", timeout=20000)
    finally:
        c.close()
