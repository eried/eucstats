"""Installing the site as an app: the manifest, the root service worker, the icons."""
import json

import pytest
from fastapi.testclient import TestClient
from PIL import Image

import config

ICONS = config.BASE_DIR / "web" / "static" / "icons"


@pytest.fixture
def client(db):
    from main import app
    return TestClient(app)


def test_manifest_is_valid_json_with_standalone_and_icons(client):
    r = client.get("/manifest.webmanifest")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/manifest+json")
    m = json.loads(r.text)
    assert m["name"] == "EUC Stats" and m["short_name"] == "EUC Stats"
    assert m["display"] == "standalone" and m["scope"] == "/" and m["start_url"] == "/?source=app"
    assert m["theme_color"] == "#070a16" and m["background_color"] == "#070a16"
    sizes = {(i["sizes"], i.get("purpose", "any")) for i in m["icons"]}
    assert ("192x192", "any") in sizes and ("512x512", "any") in sizes
    assert ("512x512", "maskable") in sizes


@pytest.mark.parametrize("name,size", [("icon-192.png", 192), ("icon-512.png", 512),
                                       ("icon-maskable-512.png", 512),
                                       ("apple-touch-icon-180.png", 180)])
def test_icons_exist_with_their_sizes(name, size):
    with Image.open(ICONS / name) as im:
        assert im.size == (size, size)


def test_maskable_and_apple_icons_are_opaque():
    """A transparent corner shows as black on iOS and as a cut-out on Android."""
    for name in ("icon-maskable-512.png", "apple-touch-icon-180.png"):
        with Image.open(ICONS / name) as im:
            assert im.convert("RGBA").getpixel((0, 0))[3] == 255


def test_sw_served_at_root_with_scope_header_and_no_cache(client):
    r = client.get("/sw.js")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/javascript")
    assert r.headers["service-worker-allowed"] == "/"
    assert "no-cache" in r.headers["cache-control"]
    assert "addEventListener(\"push\"" in r.text and "notificationclick" in r.text


def test_sw_has_no_fetch_handler(client):
    assert "\"fetch\"" not in client.get("/sw.js").text


def test_page_head_links_manifest_and_touch_icon(client):
    html = client.get("/").text
    head = html.split("</head>")[0]
    assert '<link rel="manifest" href="/manifest.webmanifest"' in head
    assert 'rel="apple-touch-icon" href="/static/icons/apple-touch-icon-180.png"' in head
    assert '<meta name="theme-color" content="#070a16"' in head
    assert '<meta name="apple-mobile-web-app-capable" content="yes"' in head


def test_a_tap_prefers_the_map_window_and_never_strands_on_another_page(client):
    """notificationclick cannot be fired headless, so the rule is read off the worker: a
    window on the map page is preferred, and any other window is navigated, not just
    messaged (nothing on /admin listens)."""
    sw = client.get("/sw.js").text
    assert 'pathname === "/"' in sw
    assert ".navigate(url)" in sw and "openWindow(url)" in sw


def test_android_badge_is_a_white_silhouette_on_transparent(client):
    """Android draws the status-bar badge from the image's alpha alone, so a full-square
    colour icon becomes a solid blob. The badge is white where the logo is, clear elsewhere."""
    with Image.open(ICONS / "badge-96.png") as im:
        assert im.size == (96, 96)
        px = list(im.convert("RGBA").getdata())
    assert all(a == 0 or (r, g, b) == (255, 255, 255) for r, g, b, a in px)
    assert px[0][3] == 0                                  # the corner is clear
    assert sum(1 for p in px if p[3] > 0) > 96 * 96 // 10  # and there is a shape
    assert 'badge: "/static/icons/badge-96.png"' in client.get("/sw.js").text


@pytest.mark.parametrize("name", ["notify.js", "notify.css", "crews.js", "crews.css"])
def test_a_changed_asset_changes_the_page_stamp(name):
    """Assets are cached for a week; the ?v= stamp is what moves browsers on. A change to
    notify.js alone left the stamp where it was, and the tap fix ran nowhere."""
    import os
    from web import public
    f = config.BASE_DIR / "web" / "static" / name
    st = f.stat()
    try:
        before = public._asset_version()
        os.utime(f, (st.st_atime, st.st_mtime + 10_000_000))
        assert public._asset_version() != before
    finally:
        os.utime(f, (st.st_atime, st.st_mtime))
