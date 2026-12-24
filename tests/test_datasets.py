"""Dataset & snapshot manager tests (operate on the conftest temp DATA_DIR)."""
import shutil
import sqlite3
from datetime import date

import pytest

from services import datasets


def _reset_active_schema():
    from database import Base, engine, init_db
    engine.dispose()
    init_db()
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    engine.dispose()


def _seed_active_rider(store_id="s1", name="Alice"):
    from database import SessionLocal
    import models
    s = SessionLocal()
    try:
        s.add(models.Rider(store_id=store_id, display_name=name, platform="google_play"))
        s.commit()
    finally:
        s.close()
    from database import engine
    engine.dispose()  # release the handle so a later swap can replace the file (Windows)


@pytest.fixture
def clean():
    d = datasets._datasets_dir()
    if d.exists():
        shutil.rmtree(d, ignore_errors=True)
    _reset_active_schema()
    yield
    from database import engine
    engine.dispose()


def test_save_lists_with_counts(clean):
    _seed_active_rider()
    slug = datasets.save_current("snap one", note="hi")
    listing = datasets.list_datasets()
    entry = next(d for d in listing["datasets"] if d["slug"] == slug)
    assert entry["riders"] == 1
    assert entry["origin"] == "manual"
    assert entry["note"] == "hi"


def test_disk_floor_uses_admin_setting_not_just_config(clean, monkeypatch):
    # Pretend the disk has 5 GB free.
    from collections import namedtuple
    Usage = namedtuple("Usage", "total used free")
    monkeypatch.setattr(datasets.shutil, "disk_usage", lambda _p: Usage(24e9, 19e9, 5e9))

    from database import SessionLocal
    from services import settings
    s = SessionLocal()

    # Admin floor 10 GB > 5 GB free -> refuses.
    settings.set_retention(s, days=30, disk_floor_gb=10, interval_s=3600)
    s.commit()
    with pytest.raises(datasets.DatasetError):
        datasets.save_current("blocked")

    # Lower the admin floor to 3 GB (< 5 free) -> the same save now goes through,
    # proving the admin setting actually drives enforcement.
    settings.set_retention(s, days=30, disk_floor_gb=3, interval_s=3600)
    s.commit()
    s.close()
    from database import engine
    engine.dispose()
    _seed_active_rider()
    assert datasets.save_current("allowed")             # no raise


def test_create_empty_has_schema_and_zero_rows(clean):
    slug = datasets.create_empty("fresh")
    path = datasets._datasets_dir() / f"{slug}.sqlite"
    st = datasets._file_stats(path)
    assert st["riders"] == 0
    assert st["trips"] == 0
    assert "is_test" not in st             # datasets no longer carry a test flag


def test_import_rejects_non_sqlite(clean, tmp_path):
    junk = tmp_path / "notadb.sqlite"
    junk.write_text("this is not a database")
    with pytest.raises(datasets.DatasetError):
        datasets.import_file(str(junk), "junk")


def test_import_rejects_missing_tables(clean, tmp_path):
    bad = tmp_path / "partial.sqlite"
    con = sqlite3.connect(str(bad))
    con.execute("CREATE TABLE riders(store_id TEXT)")  # no trips table
    con.commit()
    con.close()
    with pytest.raises(datasets.DatasetError):
        datasets.import_file(str(bad), "partial")


def test_import_accepts_valid(clean, tmp_path):
    good = tmp_path / "real.sqlite"
    con = sqlite3.connect(str(good))
    con.execute("CREATE TABLE riders(store_id TEXT)")
    con.execute("CREATE TABLE trips(trip_uuid TEXT)")
    con.commit()
    con.close()
    slug = datasets.import_file(str(good), "real data")
    assert datasets._get_entry(slug)["origin"] == "imported"


def test_switch_roundtrip(clean):
    _seed_active_rider("s1", "Alice")
    with_alice = datasets.save_current("with-alice")
    empty = datasets.create_empty("go-live")

    datasets.switch_to(empty)
    st = datasets._file_stats(datasets._active())
    assert st["riders"] == 0
    assert datasets.list_datasets()["active"] == empty

    from database import engine
    engine.dispose()
    datasets.switch_to(with_alice)
    st = datasets._file_stats(datasets._active())
    assert st["riders"] == 1


def test_switch_makes_safety_backup(clean):
    _seed_active_rider()
    target = datasets.create_empty("target")
    datasets.switch_to(target)
    pre = [d for d in datasets.list_datasets()["datasets"] if d["origin"] == "pre-switch"]
    assert len(pre) == 1


def test_switch_skips_backup_when_active_is_empty(clean):
    # active dataset has no riders/trips -> no pre-switch backup should be made
    target = datasets.create_empty("target")
    datasets.switch_to(target)
    pre = [d for d in datasets.list_datasets()["datasets"] if d["origin"] == "pre-switch"]
    assert pre == []


def test_auto_backup_idempotent_and_rotates(clean):
    _seed_active_rider()
    datasets.auto_backup(keep=2, today=date(2026, 6, 1))
    datasets.auto_backup(keep=2, today=date(2026, 6, 1))   # same day -> no dupe
    datasets.auto_backup(keep=2, today=date(2026, 6, 2))
    datasets.auto_backup(keep=2, today=date(2026, 6, 3))   # should prune 06-01
    autos = [d["slug"] for d in datasets.list_datasets()["datasets"] if d["origin"] == "auto"]
    assert sorted(autos) == ["auto-2026-06-02", "auto-2026-06-03"]


def test_delete_removes_file_and_entry(clean):
    _seed_active_rider()
    slug = datasets.save_current("temp")
    path = datasets._datasets_dir() / f"{slug}.sqlite"
    assert path.exists()
    datasets.delete(slug)
    assert not path.exists()
    assert datasets._get_entry(slug) is None


def test_prune_autos_keeps_manual_and_newest(clean):
    _seed_active_rider()
    datasets.save_current("keep me", origin="manual")
    for i in range(5):
        datasets.save_current(f"auto {i}", origin="auto")
    deleted = datasets.prune_autos(keep=2)
    assert deleted == 3
    rows = datasets.list_datasets()["datasets"]
    assert len([d for d in rows if d["origin"] == "auto"]) == 2
    assert len([d for d in rows if d["origin"] == "manual"]) == 1   # manual never pruned


def test_prune_autos_counts_each_origin_separately(clean):
    """A busy afternoon of admin edits must not rotate away the daily backups: each kind of
    automatic snapshot keeps its own newest `keep`."""
    _seed_active_rider()
    for i in range(3):
        datasets.save_current(f"auto {i}", origin="auto")
    for i in range(5):
        datasets.save_current(f"edit {i}", origin="pre-edit")    # all newer than the dailies
    datasets.prune_autos(keep=3)
    rows = datasets.list_datasets()["datasets"]
    assert len([d for d in rows if d["origin"] == "auto"]) == 3
    assert len([d for d in rows if d["origin"] == "pre-edit"]) == 3
