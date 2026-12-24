"""Admin rows cannot be turned into script by a rider id or trip id.

Both ids are chosen by the client. The rows used `onclick="location='...{html.escape(id)}'"`,
and the browser decodes `&#x27;` back to `'` before it runs the handler, so the escape did not
help: a store_id of `x';alert(1)//` ran with the admin session on one click. The approve and
reject forms put the trip id into an unquoted `action=` with no escaping at all.
"""
import json
from datetime import datetime

import pyotp
from fastapi.testclient import TestClient

import config
import models
from main import app

EVIL_SID = "x';alert(1)//"
EVIL_UUID = "a autofocus onfocus=alert(2) x"


def _signed_in(client):
    if config.ADMIN_STATE_FILE.exists():
        config.ADMIN_STATE_FILE.unlink()
    client.get("/admin")
    state = json.loads(config.ADMIN_STATE_FILE.read_text())
    state["admin_require_pairing"] = False
    config.ADMIN_STATE_FILE.write_text(json.dumps(state))
    client.post("/admin/verify-totp", data={"code": pyotp.TOTP(state["totp_secret"]).now()})


def test_hostile_ids_cannot_become_script_in_the_dashboard(db):
    db.add(models.Rider(store_id=EVIL_SID, display_name="Evil", platform="google_play"))
    db.commit()
    db.add(models.Trip(trip_uuid=EVIL_UUID, rider_store_id=EVIL_SID, distance_km=1.0,
                       validation_status="flagged", flag_reasons=["test"],
                       start_utc=datetime(2026, 6, 1), end_utc=datetime(2026, 6, 1)))
    db.commit()
    with TestClient(app) as client:
        _signed_in(client)
        r = client.get("/admin")
        assert r.status_code == 200
        page = r.text
    assert "x';alert" not in page
    assert "onclick=\"location=" not in page
    assert " autofocus onfocus" not in page
    assert "/admin/explorer/rider/x%27%3Balert%281%29%2F%2F" in page
