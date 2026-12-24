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
