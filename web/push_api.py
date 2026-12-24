"""The device side of web push: the public key, what a device may follow, and (un)subscribing.

The crew pass is optional here. A signed-in device may follow crew topics; any device may
follow public ones. `state` and `subscribe` take the endpoint in a POST body rather than a
query string, so a device's push address never lands in an access log.
"""
from __future__ import annotations

import os

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from database import get_db
from models import PushSubscription, PushTopic, utcnow
from services import pairing, push, push_keys, ratelimit, settings

router = APIRouter(prefix="/api/v1/push")

PER_MINUTE = 30
MAX_ENDPOINT = 1024


def _ip(request: Request) -> str:
    from services.ratelimit import client_ip
    return client_ip(request)


def _limit(request: Request) -> None:
    key = f"push:{_ip(request)}"
    if not ratelimit.hit(key, PER_MINUTE, window_s=60.0):
        raise HTTPException(429, '{"code": "rate_limited:push"}',
                            headers={"Retry-After": str(ratelimit.retry_after(key, window_s=60.0))})


def _key_ok(v, size: int, first: bytes = b"") -> bool:
    """A browser key: urlsafe base64 of exactly `size` bytes (a P-256 point starts 0x04)."""
    import base64
    if not isinstance(v, str) or len(v) > 200:
        return False
    try:
        raw = base64.urlsafe_b64decode(v + "=" * (-len(v) % 4))
    except Exception:
        return False
    return len(raw) == size and raw.startswith(first)


def _session(request: Request, db: Session):
    return pairing.session(db, request.cookies.get(pairing.COOKIE), scope="crew")


def _state(db: Session, ws, endpoint: str | None) -> dict:
    store_id = ws.store_id if ws else None
    sub = db.get(PushSubscription, endpoint) if endpoint else None
    following = []
    if sub is not None:
        following = sorted(t.topic for t in
                           db.query(PushTopic).filter(PushTopic.endpoint == sub.endpoint))
    return {"enabled": settings.get_push(db)["enabled"],
            "signed_in": ws is not None,
            "known": sub is not None,
            "lang": sub.lang if sub is not None else None,
            "following": following,
            "topics": [{"id": t.id, "label_key": t.label_key, "section": t.section}
                       for t in push.topics_for(db, store_id)]}


@router.get("/key")
def key():
    return {"key": push_keys.public_key()}


@router.post("/state")
def state(payload: dict, request: Request, db: Session = Depends(get_db)):
    _limit(request)
    ep = payload.get("endpoint") if isinstance(payload, dict) else None
    return _state(db, _session(request, db), ep if isinstance(ep, str) else None)


# The push services browsers use. The server POSTs every alert to the stored endpoint, so an
# open list let anyone point it at any host, other services on this box included.
PUSH_HOSTS = ("fcm.googleapis.com", "updates.push.services.mozilla.com")
PUSH_SUFFIXES = (".push.apple.com", ".notify.windows.com")
_EXTRA = tuple(h.strip() for h in os.environ.get("EUCSTATS_PUSH_EXTRA_HOSTS", "").split(",")
               if h.strip())                  # tests: their own fake push host


def _push_host_ok(ep: str) -> bool:
    from urllib.parse import urlsplit
    try:
        u = urlsplit(ep)
        port = u.port
    except ValueError:
        return False
    host = (u.hostname or "").lower()
    if u.scheme != "https" or port not in (None, 443) or u.username or u.password:
        return False
    return host in PUSH_HOSTS or host in _EXTRA or any(host.endswith(x) for x in PUSH_SUFFIXES)


@router.post("/subscribe")
def subscribe(payload: dict, request: Request, db: Session = Depends(get_db)):
    _limit(request)
    sub = (payload or {}).get("subscription") or {}
    ep = sub.get("endpoint") if isinstance(sub, dict) else None
    keys = (sub.get("keys") or {}) if isinstance(sub, dict) else {}
    if (not isinstance(ep, str) or not ep.startswith("https://") or len(ep) > MAX_ENDPOINT
            or not _push_host_ok(ep)
            or not _key_ok(keys.get("p256dh"), 65, b"") or not _key_ok(keys.get("auth"), 16)):
        raise HTTPException(422, '{"code": "bad_subscription"}')
    if not settings.get_push(db)["enabled"]:
        raise HTTPException(403, '{"code": "push_disabled"}')
    topics = payload.get("topics")
    if topics is None:
        topics = []
    if not isinstance(topics, list) or not all(isinstance(t, str) for t in topics):
        raise HTTPException(422, '{"code": "bad_topics"}')
    ws = _session(request, db)
    allowed = {t.id for t in push.topics_for(db, ws.store_id if ws else None)}
    wanted = [t for t in dict.fromkeys(topics) if t in allowed]
    lang = payload.get("lang") if isinstance(payload.get("lang"), str) else "en"

    row = db.get(PushSubscription, ep)
    if not wanted:
        # Following nothing is not a subscription: nothing would ever be sent to it, so it is
        # not stored (and an existing one is forgotten).
        push.forget(db, ep)
        return _state(db, ws, None)
    if row is None:
        # Insert-or-keep: a second tap racing the first may have written the row between the
        # lookup above and here, and that must not be a database error.
        from sqlalchemy.dialects.sqlite import insert
        db.execute(insert(PushSubscription)
                   .values(endpoint=ep, p256dh="", auth="", created_at=utcnow())
                   .on_conflict_do_nothing(index_elements=["endpoint"]))
        row = db.get(PushSubscription, ep)
    row.p256dh, row.auth, row.lang = keys["p256dh"], keys["auth"], lang[:16]
    row.session_id = ws.session_id if ws else None
    row.store_id = ws.store_id if ws else None
    db.flush()
    db.query(PushTopic).filter(PushTopic.endpoint == ep).delete()
    for t in wanted:
        db.add(PushTopic(endpoint=ep, topic=t))
    db.commit()
    if row.store_id:
        push.cap_devices(db, row.store_id)
    return _state(db, ws, ep)


@router.post("/unsubscribe")
def unsubscribe(payload: dict, request: Request, db: Session = Depends(get_db)):
    _limit(request)
    ep = (payload or {}).get("endpoint")
    if isinstance(ep, str) and ep:
        push.forget(db, ep)
    return {"ok": True}


@router.get("/alert/{alert_id}")
def alert(alert_id: str, db: Session = Depends(get_db)):
    """The squares behind one "squares taken" alert, for the map a tap opens."""
    from services import push_crew
    a = push_crew.alert(db, alert_id)
    if a is None:
        raise HTTPException(404, '{"code": "no_alert"}')
    return a
