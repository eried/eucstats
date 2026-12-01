"""Unreviewed flagged trips are rejected after three months; nothing else is touched."""
from datetime import datetime, timedelta

from models import Rider, Trip
from services.flags import settle_stale_flags

NOW = datetime(2026, 12, 1, 12, 0, 0)


def _trip(db, uuid, status, age_days, reasons='["teleport"]'):
    if db.get(Rider, "r1") is None:
        db.add(Rider(store_id="r1", display_name="r1", flag="NO"))
    db.add(Trip(trip_uuid=uuid, rider_store_id="r1", validation_status=status,
                flag_reasons=reasons, created_at=NOW - timedelta(days=age_days)))
    db.commit()


def test_only_flagged_trips_older_than_ninety_days_are_rejected(db):
    _trip(db, "old-flag", "flagged", 91)
    _trip(db, "young-flag", "flagged", 89)
    _trip(db, "old-ok", "validated", 200, reasons=None)
    assert settle_stale_flags(db, now=NOW) == 1
    got = {t.trip_uuid: t.validation_status for t in db.query(Trip)}
    assert got == {"old-flag": "rejected", "young-flag": "flagged", "old-ok": "validated"}
    assert db.get(Trip, "old-flag").flag_reasons == '["teleport"]', "the reason stays readable"


def test_a_second_pass_finds_nothing(db):
    _trip(db, "old-flag", "flagged", 120)
    assert settle_stale_flags(db, now=NOW) == 1
    assert settle_stale_flags(db, now=NOW) == 0


def test_the_app_is_given_a_final_verdict():
    from services.ingest import _verdict
    assert _verdict("rejected") == "rejected"
