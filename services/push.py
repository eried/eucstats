"""Web Push: the topics a device can follow, and sending to the devices that follow them.

A topic is a kind of alert (`crew:join`, later perhaps `board:longest_ride`). Each one says
who receives a given event, how its text reads in a given language, and where a tap goes.
Senders call `publish(db, topic_id, event)`; nothing else here needs to know what a crew or
a leaderboard is. Adding a topic is adding a `Topic` to REGISTRY.

Sending never blocks the caller. `publish` renders the messages and puts them on a queue that
one daemon thread drains, with its own database session for the bookkeeping (a 404/410 from
the push service forgets the device; five failures in a row do too). A restart loses what is
queued, which for an alert is acceptable.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import queue
import secrets
import threading
import time
from dataclasses import dataclass
from typing import Callable
from urllib.parse import urlparse

from models import PushSubscription, PushTopic, utcnow

_log = logging.getLogger("eucstats.push")

SUBJECT = "https://eucstats.ried.no"   # VAPID contact: a URL, never an email address
TTL_S = 24 * 3600                       # a push service may hold an alert this long
MAX_FAILS = 5

SYNC = False                            # tests set this to send inline


@dataclass(frozen=True)
class Topic:
    id: str
    label_key: str
    section: str
    needs_pass: bool
    roles: tuple | None
    # store_ids to send to for an event; None means every follower (a public topic)
    recipients: Callable
    render: Callable                    # (event, lang) -> (title, body)
    url: Callable                       # event -> path a tap opens


REGISTRY: dict[str, Topic] = {}


def register(t: Topic) -> Topic:
    REGISTRY[t.id] = t
    return t


# --- text ------------------------------------------------------------------------------

_ONE_AT_X1 = {"ru", "uk"}
_FEW_TO_4 = {"cs", "sk"}


def plural_key(one: str, few: str, many: str, n: int, lang: str) -> str:
    """The same rule as `pluralKey` in crews.js, so an alert counts the way the page does."""
    d, h = n % 10, n % 100
    if one and (n == 1 or (lang in _ONE_AT_X1 and d == 1 and h != 11)):
        return one
    if few and lang in _FEW_TO_4:
        return few if 2 <= n <= 4 else many
    if few and lang == "ro":
        return few if n == 0 or 1 <= h <= 19 else many
    if few and 2 <= d <= 4 and (h < 12 or h > 14):
        return few
    return many


def text(key: str, lang: str, **kw) -> str:
    """`key` in `lang`, falling back to English per key, with `{name}` placeholders filled."""
    from web import i18n
    table = (i18n.TRANSLATIONS or {}).get(lang) or {}
    s = table.get(key) or i18n.EN.get(key) or key
    for k, v in kw.items():
        s = s.replace("{" + k + "}", str(v))
    return s


def counted(one: str, few: str, many: str, n: int, lang: str) -> str:
    return text(plural_key(one, few, many, n, lang), lang, n=n)


# --- who may follow what ---------------------------------------------------------------

def _role(db, store_id: str | None) -> str | None:
    if not store_id:
        return None
    from services import crews
    m = crews.membership(db, store_id)
    return m.role if (m is not None and m.status == "active") else None


def topics_for(db, store_id: str | None) -> list[Topic]:
    """The topics this reader may follow: crew-pass topics only when signed in, and a topic
    with roles only for an active member holding one of them."""
    role = _role(db, store_id)
    out = []
    for t in REGISTRY.values():
        if t.needs_pass and not store_id:
            continue
        if t.roles is not None and role not in t.roles:
            continue
        out.append(t)
    return out


# --- publish ---------------------------------------------------------------------------

def publish(db, topic_id: str, event: dict) -> int:
    """Queue `topic_id`'s alert for every device that follows it and should get this event.
    Returns how many were queued. Does nothing while the admin switch is off."""
    from services import settings
    if not settings.get_push(db)["enabled"]:
        return 0
    t = REGISTRY[topic_id]
    who = t.recipients(db, event)
    q = (db.query(PushSubscription)
         .join(PushTopic, PushTopic.endpoint == PushSubscription.endpoint)
         .filter(PushTopic.topic == topic_id))
    if who is not None:
        who = list(who)
        if not who:
            return 0
        q = q.filter(PushSubscription.store_id.in_(who))
    url = t.url(event)
    # A phone replaces a shown notification that has the same tag. One tag per event keeps
    # the copies on a rider's devices as one alert, while two events stay two alerts.
    tag = f"{topic_id}:{secrets.token_hex(4)}"
    n = 0
    for sub in q.all():
        title, body = t.render(event, sub.lang or "en")
        payload = json.dumps({"title": title, "body": body, "url": url, "tag": tag},
                             ensure_ascii=False)
        _enqueue({"endpoint": sub.endpoint, "p256dh": sub.p256dh, "auth": sub.auth}, payload)
        n += 1
    return n


def forget(db, endpoint: str) -> None:
    """Delete one device and everything it follows."""
    db.query(PushTopic).filter(PushTopic.endpoint == endpoint).delete()
    db.query(PushSubscription).filter(PushSubscription.endpoint == endpoint).delete()
    db.commit()


def drop_session(db, session_id: str) -> None:
    """A crew-pass session ended: its devices lose the topics that need the pass, and any
    device left following nothing is deleted. Public topics stay."""
    if not session_id:
        return
    pass_topics = [t.id for t in REGISTRY.values() if t.needs_pass]
    for sub in db.query(PushSubscription).filter(PushSubscription.session_id == session_id).all():
        if pass_topics:
            (db.query(PushTopic)
             .filter(PushTopic.endpoint == sub.endpoint, PushTopic.topic.in_(pass_topics))
             .delete(synchronize_session=False))
        sub.session_id = None
        sub.store_id = None
        left = db.query(PushTopic).filter(PushTopic.endpoint == sub.endpoint).count()
        if not left:
            db.delete(sub)
    db.commit()


# --- the wire --------------------------------------------------------------------------

def _b64d(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _build_request(sub: dict, payload: str) -> tuple[str, dict, bytes]:
    """The encrypted body (RFC 8291, aes128gcm) and the VAPID headers (RFC 8292)."""
    import http_ece
    from cryptography.hazmat.primitives.asymmetric import ec
    from py_vapid import Vapid02
    from services import push_keys

    server = ec.generate_private_key(ec.SECP256R1())     # fresh per message, as the RFC asks
    body = http_ece.encrypt(payload.encode("utf-8"), salt=os.urandom(16), private_key=server,
                            dh=_b64d(sub["p256dh"]), auth_secret=_b64d(sub["auth"]),
                            version="aes128gcm")
    u = urlparse(sub["endpoint"])
    vapid = Vapid02.from_pem(push_keys.private_key_pem().encode())
    auth = vapid.sign({"aud": f"{u.scheme}://{u.netloc}", "exp": int(time.time()) + 12 * 3600,
                       "sub": SUBJECT})
    headers = {"Content-Encoding": "aes128gcm", "TTL": str(TTL_S), "Urgency": "normal",
               "Content-Type": "application/octet-stream",
               "Authorization": auth["Authorization"]}
    return sub["endpoint"], headers, body


def _send_one(sub: dict, payload: str) -> int:
    """Send one message; returns the HTTP status (0 when the request itself failed)."""
    import httpx
    try:
        # Inside the try: a key the browser handed us that cannot encrypt is a failed
        # delivery like any other, so it is counted and the device eventually forgotten.
        url, headers, body = _build_request(sub, payload)
        r = httpx.post(url, headers=headers, content=body, timeout=10.0)
        return r.status_code
    except Exception:
        return 0


# --- the queue and its thread ----------------------------------------------------------

_q: "queue.SimpleQueue[tuple[dict, str]]" = queue.SimpleQueue()
_thread: threading.Thread | None = None
_thread_lock = threading.Lock()
_stats = {"sent": 0, "failed": 0, "removed": 0}
_stats_lock = threading.Lock()


def _bump(k: str) -> None:
    with _stats_lock:
        _stats[k] += 1


def _record(db, endpoint: str, status: int) -> None:
    sub = db.get(PushSubscription, endpoint)
    if sub is None:
        return
    if 200 <= status < 300:
        sub.last_ok_at = utcnow()
        sub.fail_count = 0
        db.commit()
        _bump("sent")
        return
    _bump("failed")
    if status == 429:
        # The push service asking us to slow down says nothing about the device: it stays,
        # and its count of real failures is left alone.
        return
    if status in (404, 410) or (sub.fail_count or 0) + 1 >= MAX_FAILS:
        forget(db, endpoint)
        _bump("removed")
        return
    sub.fail_count = (sub.fail_count or 0) + 1
    db.commit()


def _deliver(sub: dict, payload: str) -> None:
    from database import SessionLocal
    status = _send_one(sub, payload)
    db = SessionLocal()
    try:
        _record(db, sub["endpoint"], status)
    except Exception:
        _log.exception("push: recording a delivery failed")
    finally:
        db.close()


def _worker() -> None:
    while True:
        sub, payload = _q.get()
        try:
            _deliver(sub, payload)
        except Exception:
            _log.exception("push: delivery failed")


def _enqueue(sub: dict, payload: str) -> None:
    global _thread
    if SYNC:
        _deliver(sub, payload)
        return
    _q.put((sub, payload))
    with _thread_lock:
        if _thread is None or not _thread.is_alive():
            _thread = threading.Thread(target=_worker, name="push-sender", daemon=True)
            _thread.start()


def drain_stats() -> str | None:
    """`push  sent=N failed=N removed=N subs=N` since the last call, or None if quiet."""
    with _stats_lock:
        s = dict(_stats)
        for k in _stats:
            _stats[k] = 0
    if not any(s.values()):
        return None
    subs = "?"
    try:
        from database import SessionLocal
        db = SessionLocal()
        try:
            subs = db.query(PushSubscription).count()
        finally:
            db.close()
    except Exception:
        pass
    return f"push  sent={s['sent']} failed={s['failed']} removed={s['removed']} subs={subs}"


# The topics themselves live beside the features they belong to; importing registers them.
from services import push_crew  # noqa: E402,F401


MAX_DEVICES = 5


def cap_devices(db, store_id: str, keep: int = MAX_DEVICES) -> int:
    """At most `keep` devices per rider, newest kept. Without a cap one signed-in rider could
    store any number of endpoints and have every crew event fan out to all of them."""
    rows = (db.query(PushSubscription).filter(PushSubscription.store_id == store_id)
            .order_by(PushSubscription.created_at.desc()).all())
    for r in rows[keep:]:
        forget(db, r.endpoint)
    return max(0, len(rows) - keep)
