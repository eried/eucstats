"""Rider-supplied text cannot carry markup into the page.

A security review found two ways in: a flag was stored exactly as the app (or anyone) sent it
and the page built `<img src=".../${flag}.png" alt="${flag}">` from it, and a display name
went into innerHTML unescaped. `x" onerror="..."` as a flag ran script for every rider who saw
that row, an admin included.
"""
import json
import pathlib
import subprocess
import tempfile

from fastapi.testclient import TestClient

import models
from main import app
from test_public_render import STUBS, _region

HOSTILE_FLAG = 'no" onerror="alert(1)//'
HOSTILE_NAME = "<svg/onload=alert()>"


def test_a_flag_that_is_not_a_country_code_is_not_stored(db):
    with TestClient(app) as client:
        r = client.post("/api/v1/riders",
                        json={"store_id": "xss_a", "display_name": "Flagger", "flag": HOSTILE_FLAG})
        assert r.status_code == 200, r.text
        assert db.get(models.Rider, "xss_a").flag is None

        r = client.post("/api/v1/riders",
                        json={"store_id": "xss_b", "display_name": "Plainflag", "flag": "NO"})
        assert db.get(models.Rider, "xss_b").flag == "NO"
        # past the once-a-month change limit, which is not what this is about
        db.get(models.Rider, "xss_b").last_flag_change = None
        db.commit()

        r = client.patch("/api/v1/riders/xss_b", json={"flag": HOSTILE_FLAG})
        assert r.status_code == 200, r.text
        db.expire_all()
        assert db.get(models.Rider, "xss_b").flag is None


def _render(e):
    js = STUBS + _region() + "\nconsole.log(JSON.stringify([rider(%s), cc(%s)]));" % (
        json.dumps(e), json.dumps(e.get("flag")))
    d = pathlib.Path(tempfile.mkdtemp(prefix="xss-"))
    f = d / "t.mjs"
    f.write_text(js, encoding="utf-8")
    r = subprocess.run(["node", str(f)], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_a_hostile_flag_or_name_renders_as_text():
    row, flag = _render({"id": "r1", "has_avatar": False, "name": HOSTILE_NAME,
                         "flag": HOSTILE_FLAG})
    assert flag == ""
    assert "onerror" not in row and "<svg" not in row, row
    assert "&lt;svg/onload=alert()&gt;" in row


def test_an_ordinary_flag_still_draws():
    _, flag = _render({"id": "r2", "name": "Tarmac", "flag": "se"})
    assert 'src="https://flagcdn.com/24x18/se.png"' in flag
    _, region = _render({"id": "r3", "name": "Scot", "flag": "gb-sct"})
    assert "gb-sct.png" in region


def test_the_profile_gives_a_picture_address_without_the_store_id(db):
    """The app put /riders/<store_id>/avatar into group rides, and the store_id is all it
    takes to change or delete a profile. The profile now names a public address to use."""
    with TestClient(app) as client:
        client.post("/api/v1/riders", json={"store_id": "pic_sid_1", "display_name": "Picture"})
        p = client.get("/api/v1/riders/pic_sid_1").json()
    assert p["public_id"] and p["public_id"] != "pic_sid_1"
    assert p["avatar_url"] == f"/api/v1/riders/{p['public_id']}/avatar"
    assert "pic_sid_1" not in p["avatar_url"]
