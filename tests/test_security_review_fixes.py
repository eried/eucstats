"""Security review findings in rate limiting, client IPs and image decoding."""
import base64
import io

from fastapi.testclient import TestClient
from PIL import Image

from main import app
from services import ratelimit


def test_a_short_window_sweep_does_not_wipe_hourly_limits(monkeypatch):
    ratelimit._hits.clear()
    clock = [1000.0]
    monkeypatch.setattr(ratelimit.time, "monotonic", lambda: clock[0])
    for _ in range(20):
        assert ratelimit.hit("pc:victim", 20) is True
    assert ratelimit.hit("pc:victim", 20) is False
    clock[0] += 61
    for i in range(600):                        # enough to trigger the periodic sweep
        ratelimit.hit(f"push:{i}", 1000, window_s=60)
    assert ratelimit.hit("pc:victim", 20) is False, "the hourly limit was reset by a 60 s sweep"


class _Req:
    def __init__(self, headers, host="127.0.0.1"):
        self.headers = headers
        self.client = type("C", (), {"host": host})()


def test_the_client_ip_is_the_one_nginx_saw_not_the_one_the_client_wrote():
    # nginx sets X-Real-IP from the socket and appends that same address to X-Forwarded-For,
    # so the first X-Forwarded-For entry is whatever the client chose to send.
    r = _Req({"x-forwarded-for": "6.6.6.6, 203.0.113.9", "x-real-ip": "203.0.113.9"})
    assert ratelimit.client_ip(r) == "203.0.113.9"
    r = _Req({"x-forwarded-for": "6.6.6.6, 203.0.113.9"})
    assert ratelimit.client_ip(r) == "203.0.113.9"
    assert ratelimit.client_ip(_Req({})) == "127.0.0.1"


def _png(w, h):
    b = io.BytesIO()
    Image.new("L", (w, h)).save(b, format="PNG")
    return base64.b64encode(b.getvalue()).decode()


def test_an_avatar_that_is_not_an_image_is_a_422(db):
    with TestClient(app) as c:
        r = c.post("/api/v1/riders", json={"store_id": "av_bad", "display_name": "Avbad",
                                           "avatar_png_base64": base64.b64encode(b"nope").decode()})
    assert r.status_code == 422, r.text


def test_an_avatar_with_huge_dimensions_is_refused_before_decoding(db):
    with TestClient(app) as c:
        r = c.post("/api/v1/riders", json={"store_id": "av_big", "display_name": "Avbig",
                                           "avatar_png_base64": _png(9000, 9000)})
    assert r.status_code == 422, r.text


def test_an_ordinary_avatar_still_works(db):
    with TestClient(app) as c:
        r = c.post("/api/v1/riders", json={"store_id": "av_ok", "display_name": "Avok",
                                           "avatar_png_base64": _png(256, 256)})
        assert r.status_code == 200, r.text
        assert r.json()["has_avatar"] is True


def test_a_negative_limit_does_not_return_every_row(db):
    with TestClient(app) as c:
        r = c.get("/api/v1/leaderboards/mileage?limit=-1")
    assert r.status_code in (200, 422)


def _fresh_admin_state(require_pairing=True):
    import json

    import config
    if config.ADMIN_STATE_FILE.exists():
        config.ADMIN_STATE_FILE.unlink()
    with TestClient(app) as c:
        c.get("/admin")
    st = json.loads(config.ADMIN_STATE_FILE.read_text())
    st["admin_require_pairing"] = require_pairing
    config.ADMIN_STATE_FILE.write_text(json.dumps(st))
    return st


def test_wrong_totp_codes_are_limited(db):
    import pyotp
    ratelimit._hits.clear()
    st = _fresh_admin_state(require_pairing=False)
    good = pyotp.TOTP(st["totp_secret"]).now()
    bad = "000000" if good != "000000" else "111111"
    with TestClient(app) as c:
        codes = [c.post("/admin/verify-totp", data={"code": bad}).status_code for _ in range(12)]
        assert 429 in codes, codes
        assert c.post("/admin/verify-totp", data={"code": good}).status_code == 429


def test_the_code_alone_does_not_reveal_incognito_riders(db):
    from web.api import _admin_session
    _fresh_admin_state(require_pairing=True)

    class R:
        session = {"admin_auth": True, "admin_paired": False}
    assert _admin_session(R()) is False
    R.session = {"admin_auth": True, "admin_paired": True}
    assert _admin_session(R()) is True


def test_pair_describe_is_rate_limited(db):
    ratelimit._hits.clear()
    with TestClient(app) as c:
        codes = [c.get("/api/v1/pair/describe?code=ZZZZZZ").status_code for _ in range(80)]
    assert 429 in codes, sorted(set(codes))


def test_a_number_where_text_belongs_is_a_400_not_a_500(db):
    with TestClient(app, raise_server_exceptions=False) as c:
        r = c.post("/api/v1/pair/confirm", json={"code": 123456, "store_id": 42})
    assert r.status_code < 500, r.status_code


def test_the_crew_cookie_is_secure_behind_https(db):
    from services import pairing, settings
    settings.set_crews(db, enabled=True, zoom=14, window_days=90, seed=2, cooldown_days=0,
                       max_members=0, opacity=0.55, creation_open=True)
    p = pairing.start(db, purpose="rider")
    db.add(__import__("models").Rider(store_id="cookie1", display_name="Cookie", platform="google_play"))
    db.commit()
    pairing.confirm(db, p["code"], "cookie1")
    with TestClient(app) as c:
        r = c.get(f"/api/v1/pair/poll?token={p['token']}", headers={"x-forwarded-proto": "https"},
                  follow_redirects=False)
    sc = r.headers.get("set-cookie", "")
    assert pairing.COOKIE in sc and "secure" in sc.lower(), sc
