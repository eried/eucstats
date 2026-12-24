"""The daily recap is marked done only once it has actually gone out.

`send_message` never raises: a network blip comes back as (False, detail). Marking the day done
regardless meant one timeout at 08:00 lost that day's recap for good.
"""
import json
from datetime import datetime

from services import telegram


def _due_config(tmp_path, monkeypatch):
    f = tmp_path / "telegram.json"
    monkeypatch.setattr(telegram, "_CONFIG_FILE", f)
    telegram.save_config({"enabled": True, "summary_enabled": True, "token": "t", "chat_id": "c",
                          "summary_time": "00:00", "summary_tz": "UTC"})
    monkeypatch.setattr(telegram, "daily_summary_text", lambda db, day, cfg: "recap")
    return f


def test_failed_send_leaves_the_day_due(db, tmp_path, monkeypatch):
    f = _due_config(tmp_path, monkeypatch)
    monkeypatch.setattr(telegram, "send_message", lambda text, cfg=None: (False, "timed out"))
    telegram.run_daily_if_due()
    assert json.loads(f.read_text())["last_summary_date"] == ""


def test_sent_recap_marks_the_day_done(db, tmp_path, monkeypatch):
    f = _due_config(tmp_path, monkeypatch)
    monkeypatch.setattr(telegram, "send_message", lambda text, cfg=None: (True, "sent"))
    telegram.run_daily_if_due()
    assert json.loads(f.read_text())["last_summary_date"] != ""


def test_save_config_replaces_the_file_whole(tmp_path, monkeypatch):
    """Written in place, a crash mid-write left a truncated file, and get_config then fell back
    to defaults: no token, recap off, and every saved setting gone."""
    f = tmp_path / "telegram.json"
    monkeypatch.setattr(telegram, "_CONFIG_FILE", f)
    telegram.save_config({"token": "old"})
    seen = []
    real_replace = telegram.os.replace
    def spy(src, dst):
        seen.append((str(src), str(dst)))
        assert json.loads(f.read_text())["token"] == "old"    # untouched until the swap
        real_replace(src, dst)
    monkeypatch.setattr(telegram.os, "replace", spy)
    telegram.save_config({"token": "new"})
    assert seen and seen[0][1] == str(f)
    assert json.loads(f.read_text())["token"] == "new"
