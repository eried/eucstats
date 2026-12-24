"""Upload problems an ingest review found, each reproduced before the fix.

* Timing: the board-temperature rate compared every sample with every later one until 60 s had
  passed, and samples that share one timestamp never pass 60 s. 4,000 of them took 7.6 s; the
  300,000 an upload may carry would have held the single worker for hours.
"""
import time

from ingest.summary import _max_temp_rate


def _pts(n, hz=5.0, same_time=False):
    from datetime import datetime, timedelta
    t0 = datetime(2026, 1, 1, 10)
    return [(t0 if same_time else t0 + timedelta(seconds=i / hz), 30 + (i % 7) * 0.1)
            for i in range(n)]


def _timed(points):
    a = time.perf_counter()
    _max_temp_rate(points, rising=True)
    return time.perf_counter() - a


def test_samples_that_share_one_timestamp_do_not_stall_the_rate():
    # was 7.6 s at 4,000 and growing with the square
    assert _timed(_pts(20000, same_time=True)) < 1.0


def test_a_long_ride_measures_its_rate_quickly():
    # 100 minutes at 5 Hz: was about 17 s
    assert _timed(_pts(30000)) < 2.0


def test_the_temperature_rate_is_unchanged_on_ordinary_data():
    from datetime import datetime, timedelta
    t0 = datetime(2026, 1, 1, 10)
    up = [(t0 + timedelta(seconds=i), 20.0 + i) for i in range(11)]
    down = [(t0 + timedelta(seconds=10 + i), 30.0 - i) for i in range(1, 11)]
    assert _max_temp_rate(up + down, rising=True) == 1.0
    assert _max_temp_rate(up + down, rising=False) == 1.0


def test_an_upload_is_processed_off_the_event_loop(db, monkeypatch):
    """`upload_trip` is async and called the synchronous ingest directly, so a slow upload held
    the one worker's event loop and every other request on the site waited behind it."""
    import asyncio
    import gzip
    import json

    from fastapi.testclient import TestClient

    from main import app
    from services.ingest import IngestService

    seen = {}

    def fake_handle(self, meta, raw):
        try:
            asyncio.get_running_loop()
            seen["on_loop"] = True
        except RuntimeError:
            seen["on_loop"] = False
        return {"trip_uuid": meta.get("trip_uuid"), "validation_status": "flagged",
                "duplicate": False}

    monkeypatch.setattr(IngestService, "handle", fake_handle)
    with TestClient(app) as client:
        files = {"trip": ("t.csv.gz", gzip.compress(b"Date\n"), "application/gzip")}
        r = client.post("/api/v1/trips", files=files,
                        data={"meta": json.dumps({"store_id": "loop1", "trip_uuid": "loop-1"})})
    assert r.status_code == 201, r.text
    assert seen == {"on_loop": False}


def test_meta_that_is_not_an_object_is_a_400(db):
    import gzip
    import json

    from fastapi.testclient import TestClient

    from main import app
    with TestClient(app) as client:
        files = {"trip": ("t.csv.gz", gzip.compress(b"Date\n"), "application/gzip")}
        r = client.post("/api/v1/trips", files=files, data={"meta": json.dumps([1, 2])})
    assert r.status_code == 400, r.text


# --- upload checks --------------------------------------------------------------------------

def _odo_csv(rows=200, fixes=1, step_km=4.9):
    """A log at 20 km/h whose odometer jumps `step_km` a row, with `fixes` GPS points."""
    lines = ["Date,Speed,GPS speed,Latitude,Longitude,Total mileage"]
    for i in range(rows):
        lat, lon = (69.65 + i * 1e-4, 18.95) if i < fixes else ("", "")
        lines.append("01.06.2026 20:%02d:%02d.000,20,20,%s,%s,%.1f"
                     % (i // 60, i % 60, lat, lon, 1000 + i * step_km))
    return ("\n".join(lines) + "\n").encode()


def _post(client, store, uuid, csv, **meta):
    from fastapi.testclient import TestClient  # noqa: F401
    import gzip
    import json
    m = {"store_id": store, "platform": "google_play", "trip_uuid": uuid,
         "tz": "Europe/Oslo", "tz_offset_min": 120, "is_mock_location": False}
    m.update(meta)
    files = {"trip": ("t.csv.gz", gzip.compress(csv), "application/gzip")}
    return client.post("/api/v1/trips", data={"meta": json.dumps(m)}, files=files)


def _client_with(store):
    from fastapi.testclient import TestClient

    from main import app
    c = TestClient(app)
    c.__enter__()
    r = c.post("/api/v1/riders", json={"store_id": store, "display_name": store[:20], "flag": "NO"})
    assert r.status_code == 200, r.text
    return c


def test_odometer_distance_with_one_gps_fix_is_held(db):
    c = _client_with("odo_one")
    try:
        r = _post(c, "odo_one", "odo-one-1", _odo_csv(fixes=1))
        assert r.status_code == 201, r.text
        assert r.json()["validation_status"] == "flagged", r.json()
    finally:
        c.__exit__(None, None, None)


def test_a_distance_faster_than_any_wheel_is_held(db):
    # plenty of GPS, but far more kilometres than the logged minutes allow
    c = _client_with("odo_fast")
    try:
        r = _post(c, "odo_fast", "odo-fast-1", _odo_csv(rows=120, fixes=0, step_km=0.5))
        assert r.status_code == 201, r.text
        body = r.json()
        assert body["validation_status"] == "flagged"
        assert "impossible_distance" in (body.get("reasons") or []), body
    finally:
        c.__exit__(None, None, None)


def test_a_trip_starting_well_in_the_future_is_refused(db):
    from datetime import timedelta

    import models
    later = (models.utcnow() + timedelta(days=2)).isoformat() + "Z"
    c = _client_with("future1")
    try:
        r = _post(c, "future1", "future-1", _odo_csv(rows=30, fixes=30, step_km=0.005),
                  start_utc=later, end_utc=later)
        assert r.status_code == 422 and "trip_in_future" in r.text, r.text
    finally:
        c.__exit__(None, None, None)


def test_a_few_hours_ahead_is_a_time_zone_slip_and_still_accepted(db):
    from datetime import timedelta

    import models
    soon = models.utcnow() + timedelta(hours=10)
    c = _client_with("future2")
    try:
        r = _post(c, "future2", "future-2", _odo_csv(rows=30, fixes=30, step_km=0.005),
                  start_utc=soon.isoformat() + "Z",
                  end_utc=(soon + timedelta(minutes=1)).isoformat() + "Z")
        assert r.status_code == 201, r.text
    finally:
        c.__exit__(None, None, None)


def test_a_closed_account_cannot_upload(db):
    import models
    c = _client_with("closed1")
    try:
        db.get(models.Rider, "closed1").deleted_at = models.utcnow()
        db.commit()
        r = _post(c, "closed1", "closed-1", _odo_csv(rows=30, fixes=30, step_km=0.005))
        assert r.status_code == 403 and "account_closed" in r.text, r.text
    finally:
        c.__exit__(None, None, None)


def test_ids_that_are_not_short_strings_are_a_400(db):
    c = _client_with("idshape")
    try:
        assert _post(c, "idshape", {"a": 1}, b"Date\n").status_code == 400
        assert _post(c, "idshape", "x" * 300, b"Date\n").status_code == 400
    finally:
        c.__exit__(None, None, None)
