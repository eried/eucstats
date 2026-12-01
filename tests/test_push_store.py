"""Push storage: the server's own VAPID key, and the two tables a device lives in."""
import base64

import config


def test_keys_are_made_once_and_kept():
    from services import push_keys
    a = push_keys.public_key()
    b = push_keys.public_key()
    assert a == b
    assert len(a) == 87
    raw = base64.urlsafe_b64decode(a + "=")
    assert len(raw) == 65 and raw[0] == 0x04
    assert (config.DATA_DIR / "vapid.json").exists()
    assert "PRIVATE KEY" in push_keys.private_key_pem()


def test_tables_exist_after_init_db(db):
    from models import PushSubscription, PushTopic
    db.add(PushSubscription(endpoint="https://push.example/abc", p256dh="k", auth="a"))
    db.add(PushTopic(endpoint="https://push.example/abc", topic="crew:join"))
    db.commit()
    s = db.get(PushSubscription, "https://push.example/abc")
    assert s.lang == "en" and s.fail_count == 0 and s.store_id is None
    assert db.query(PushTopic).filter_by(endpoint=s.endpoint).one().topic == "crew:join"
