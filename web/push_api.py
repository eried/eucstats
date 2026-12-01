"""The device side of web push: the public key, what a device may follow, and (un)subscribing.

The crew pass is optional here. A signed-in device may follow crew topics; any device may
follow public ones. `state` and `subscribe` take the endpoint in a POST body rather than a
query string, so a device's push address never lands in an access log.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from database import get_db
from models import PushSubscription, PushTopic, utcnow
from services import pairing, push, push_keys, ratelimit, settings

router = APIRouter(prefix="/api/v1/push")

PER_MINUTE = 30
MAX_ENDPOINT = 1024


def _ip(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()
    return request.headers.get("x-real-ip") or (request.client.host if request.client else "?")


def _limit(request: Request) -> None:
    key = f"push:{_ip(request)}"
    if not ratelimit.hit(key, PER_MINUTE, window_s=60.0):
        raise HTTPException(429, '{"code": "rate_limited:push"}',
                            headers={"Retry-After": str(ratelimit.retry_after(key, window_s=60.0))})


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


@router.post("/subscribe")
def subscribe(payload: dict, request: Request, db: Session = Depends(get_db)):
    _limit(request)
    sub = (payload or {}).get("subscription") or {}
    ep = sub.get("endpoint") if isinstance(sub, dict) else None
    keys = (sub.get("keys") or {}) if isinstance(sub, dict) else {}
    if (not isinstance(ep, str) or not ep.startswith("https://") or len(ep) > MAX_ENDPOINT
            or not isinstance(keys.get("p256dh"), str) or not isinstance(keys.get("auth"), str)):
        raise HTTPException(422, '{"code": "bad_subscription"}')
    if not settings.get_push(db)["enabled"]:
        raise HTTPException(403, '{"code": "push_disabled"}')
    ws = _session(request, db)
    allowed = {t.id for t in push.topics_for(db, ws.store_id if ws else None)}
    wanted = [t for t in dict.fromkeys(payload.get("topics") or []) if t in allowed]
    lang = payload.get("lang") if isinstance(payload.get("lang"), str) else "en"

    row = db.get(PushSubscription, ep)
    if row is None:
        row = PushSubscription(endpoint=ep, created_at=utcnow())
        db.add(row)
    row.p256dh, row.auth, row.lang = keys["p256dh"], keys["auth"], lang[:16]
    row.session_id = ws.session_id if ws else None
    row.store_id = ws.store_id if ws else None
    db.flush()
    db.query(PushTopic).filter(PushTopic.endpoint == ep).delete()
    for t in wanted:
        db.add(PushTopic(endpoint=ep, topic=t))
    db.commit()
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
