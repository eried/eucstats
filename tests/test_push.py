"""The topic registry, publish, and the sender's bookkeeping."""
import pytest

from models import PushSubscription, PushTopic
from services import push, settings


class _Calls(list):
    status: dict


@pytest.fixture
def sent(monkeypatch, db):
    calls = _Calls()
    status = {"code": 201}

    def fake(sub, payload):
        calls.append((sub["endpoint"], payload))
        return status["code"]

    monkeypatch.setattr(push, "_send_one", fake)
    monkeypatch.setattr(push, "SYNC", True)
    settings.set_push(db, True)
    push.drain_stats()
    calls.status = status
    return calls


def _sub(db, ep, store_id="r1", topics=("crew:join",), lang="en", session_id="s1"):
    db.add(PushSubscription(endpoint=ep, p256dh="k", auth="a", lang=lang,
                            store_id=store_id, session_id=session_id))
    for t in topics:
        db.add(PushTopic(endpoint=ep, topic=t))
    db.commit()


@pytest.fixture
def fake_topic(monkeypatch):
    """A topic of the test's own, so these tests do not depend on the crew rules."""
    t = push.Topic(id="test:ping", label_key="test.label", section="test", needs_pass=True,
                   roles=None, recipients=lambda db, ev: ["r1"],
                   render=lambda ev, lang: (push.text("test.title", lang),
                                            push.text("test.body", lang, who=ev["who"])),
                   url=lambda ev: "/#x")
    monkeypatch.setitem(push.REGISTRY, t.id, t)
    from web import i18n
    monkeypatch.setitem(i18n.EN, "test.title", "Hello")
    monkeypatch.setitem(i18n.EN, "test.body", "{who} says hi")
    monkeypatch.setitem(i18n.TRANSLATIONS, "de", {"test.body": "{who} grüßt"})
    return t


def test_publish_is_silent_when_switched_off(db, sent, fake_topic):
    _sub(db, "https://p/1", topics=("test:ping",))
    settings.set_push(db, False)
    assert push.publish(db, "test:ping", {"who": "Kari"}) == 0
    assert sent == []


def test_switch_defaults_to_off(db):
    assert settings.get_push(db) == {"enabled": False}


def test_only_followers_of_the_topic_get_it(db, sent, fake_topic):
    _sub(db, "https://p/1", topics=("test:ping",))
    _sub(db, "https://p/2", topics=("crew:join",))
    assert push.publish(db, "test:ping", {"who": "Kari"}) == 1
    assert [c[0] for c in sent] == ["https://p/1"]


def test_text_is_in_the_devices_language(db, sent, fake_topic):
    import json
    _sub(db, "https://p/de", topics=("test:ping",), lang="de")
    _sub(db, "https://p/fr", topics=("test:ping",), lang="fr")
    push.publish(db, "test:ping", {"who": "Kari"})
    bodies = {ep: json.loads(p) for ep, p in sent}
    assert bodies["https://p/de"]["body"] == "Kari grüßt"
    assert bodies["https://p/de"]["title"] == "Hello"           # missing key: English
    assert bodies["https://p/fr"]["body"] == "Kari says hi"     # unknown locale: English
    assert bodies["https://p/fr"]["url"] == "/#x" and bodies["https://p/fr"]["tag"].startswith("test:ping")


def test_gone_endpoint_is_forgotten(db, sent, fake_topic):
    _sub(db, "https://p/1", topics=("test:ping",))
    sent.status["code"] = 410
    push.publish(db, "test:ping", {"who": "Kari"})
    db.expire_all()
    assert db.get(PushSubscription, "https://p/1") is None
    assert db.query(PushTopic).count() == 0


def test_five_failures_in_a_row_forget_it(db, sent, fake_topic):
    _sub(db, "https://p/1", topics=("test:ping",))
    sent.status["code"] = 500
    for _ in range(4):
        push.publish(db, "test:ping", {"who": "Kari"})
    db.expire_all()
    assert db.get(PushSubscription, "https://p/1").fail_count == 4
    sent.status["code"] = 201
    push.publish(db, "test:ping", {"who": "Kari"})
    db.expire_all()
    row = db.get(PushSubscription, "https://p/1")
    assert row.fail_count == 0 and row.last_ok_at is not None
    sent.status["code"] = 500
    for _ in range(5):
        push.publish(db, "test:ping", {"who": "Kari"})
    db.expire_all()
    assert db.get(PushSubscription, "https://p/1") is None


def test_drop_session_keeps_public_topics(db, monkeypatch, fake_topic):
    pub = push.Topic(id="test:public", label_key="x", section="test", needs_pass=False,
                     roles=None, recipients=lambda db, ev: None,
                     render=lambda ev, lang: ("t", "b"), url=lambda ev: "/")
    monkeypatch.setitem(push.REGISTRY, pub.id, pub)
    _sub(db, "https://p/1", topics=("test:ping", "test:public"), session_id="s1")
    _sub(db, "https://p/2", topics=("test:ping",), session_id="s1")
    _sub(db, "https://p/3", topics=("test:ping",), session_id="other")
    push.drop_session(db, "s1")
    db.expire_all()
    one = db.get(PushSubscription, "https://p/1")
    assert one is not None and one.store_id is None and one.session_id is None
    assert [t.topic for t in db.query(PushTopic).filter_by(endpoint="https://p/1")] == ["test:public"]
    assert db.get(PushSubscription, "https://p/2") is None
    assert db.get(PushSubscription, "https://p/3") is not None


def test_drain_stats_counts_and_resets(db, sent, fake_topic):
    assert push.drain_stats() is None
    _sub(db, "https://p/1", topics=("test:ping",))
    _sub(db, "https://p/2", topics=("test:ping",), store_id="r1")
    push.publish(db, "test:ping", {"who": "Kari"})
    line = push.drain_stats()
    assert line.startswith("push  sent=2 failed=0 removed=0")
    assert "https" not in line and "r1" not in line
    assert push.drain_stats() is None


def test_plural_form_follows_the_locale():
    assert push.plural_key("one", "few", "many", 1, "en") == "one"
    assert push.plural_key("one", "few", "many", 21, "ru") == "one"
    assert push.plural_key("one", "few", "many", 22, "ru") == "few"
    assert push.plural_key("one", "few", "many", 22, "cs") == "many"
    assert push.plural_key("one", "few", "many", 3, "cs") == "few"
    assert push.plural_key("one", "few", "many", 15, "ro") == "few"
    assert push.plural_key("one", "few", "many", 25, "ro") == "many"
    assert push.plural_key("one", "few", "many", 10, "en") == "many"


def test_request_is_encrypted_for_the_device_and_signed():
    """The one real-crypto test: what goes over the wire decrypts with the device's key."""
    import base64
    import http_ece
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from services import push_keys

    dev = ec.generate_private_key(ec.SECP256R1())
    pub = dev.public_key().public_bytes(serialization.Encoding.X962,
                                        serialization.PublicFormat.UncompressedPoint)
    auth = b"0123456789abcdef"
    b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()
    sub = {"endpoint": "https://fcm.googleapis.com/fcm/send/abc", "p256dh": b64(pub), "auth": b64(auth)}
    url, headers, body = push._build_request(sub, '{"title":"x"}')
    assert url == sub["endpoint"]
    assert headers["Content-Encoding"] == "aes128gcm" and int(headers["TTL"]) > 0
    assert headers["Authorization"].startswith("vapid t=")
    assert "k=" + push_keys.public_key() in headers["Authorization"]
    plain = http_ece.decrypt(body, private_key=dev, auth_secret=auth, version="aes128gcm")
    assert plain == b'{"title":"x"}'


def test_a_device_with_a_broken_key_is_counted_and_finally_forgotten(db, monkeypatch, fake_topic):
    """A key that cannot encrypt must count as a failed delivery, not raise past the books."""
    monkeypatch.setattr(push, "SYNC", True)
    settings.set_push(db, True)
    _sub(db, "https://p/bad", topics=("test:ping",))
    for _ in range(push.MAX_FAILS):
        push.publish(db, "test:ping", {"who": "Kari"})       # real _send_one, bad key
    db.expire_all()
    assert db.get(PushSubscription, "https://p/bad") is None


def test_rate_limit_replies_never_forget_a_device(db, sent, fake_topic):
    """429 is the push service saying "later", not "gone": a working device is kept."""
    _sub(db, "https://p/1", topics=("test:ping",))
    sent.status["code"] = 429
    for _ in range(push.MAX_FAILS + 2):
        push.publish(db, "test:ping", {"who": "Kari"})
    db.expire_all()
    row = db.get(PushSubscription, "https://p/1")
    assert row is not None and (row.fail_count or 0) == 0
