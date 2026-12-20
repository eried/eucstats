"""Clarity events: what a rider does on the map, tagged by name so Clarity can count it.

A visit alone says nothing about which parts of the page get used. These pin the names the
page sends, and that they carry no crew slug, rider id or anything else that names a person.
"""
import re

import pytest

pytest.importorskip("playwright", reason="needs the playwright package to drive a browser")

import models  # noqa: E402
from test_crews_browser import browser, site  # noqa: E402,F401
from test_notify_browser import _db, _my_crew, _ready, _signed, world  # noqa: E402,F401

# Stands in for the Clarity tag, which the test server does not load: same global, and it
# records what the page hands it.
SPY = "window.__cl = []; window.clarity = function () { window.__cl.push([].slice.call(arguments)); };"


def _events(pg):
    return [a[1] for a in pg.evaluate("() => window.__cl") if a and a[0] == "event"]


def _spied(browser, world, who):  # noqa: F811
    c, pg = _signed(browser, world, who)
    c.add_init_script(SPY)
    return c, pg


def test_opening_a_panel_and_turning_alerts_on_and_off_are_tagged(browser, world):  # noqa: F811
    c, pg = _spied(browser, world, "ntf-mem")
    try:
        _ready(pg)
        _my_crew(pg)
        pg.click("details.crewmine-wrap > summary .ntfbell")
        pg.wait_for_selector("#sheetbody [data-act=on]", timeout=10000)
        pg.click("#sheetbody [data-act=on]")
        pg.wait_for_selector("#sheetbody [data-act=off]", timeout=10000)
        pg.click("#sheetbody [data-act=off]")
        pg.wait_for_selector("#sheetbody [data-act=on]", timeout=10000)
        ev = _events(pg)
        assert "panel_crews" in ev
        assert "push_on" in ev and "push_off" in ev
        assert ev.index("push_on") < ev.index("push_off")
    finally:
        c.close()


def test_joining_a_crew_is_tagged_without_its_name(browser, world):  # noqa: F811
    db = _db()
    try:
        sid = "ntf-cl-new"
        if db.get(models.Rider, sid) is None:
            db.add(models.Rider(store_id=sid, display_name=sid, platform="google_play", flag="NO"))
            db.commit()
        slug = db.get(models.Clan, world["clan_id"]).slug
    finally:
        db.close()
    c, pg = _spied(browser, world, sid)
    try:
        _ready(pg)
        pg.click(".dock button[data-p=crews]")
        sel = f'[data-join="{slug}"]'
        pg.wait_for_selector(sel, state="attached", timeout=20000)
        pg.evaluate("s => document.querySelector(s).click()", sel)
        pg.wait_for_function("() => (window.__cl || []).some(a => a[1] === 'crew_join')",
                             timeout=10000)
        ev = _events(pg)
        assert all(re.fullmatch(r"[a-z_]+", e) for e in ev), ev
        assert not any(slug in e for e in ev)
    finally:
        c.close()
