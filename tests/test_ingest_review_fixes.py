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
