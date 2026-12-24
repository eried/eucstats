"""The endpoints EUC Game, the browser game, talks to. See `services/game.py`.

The game lives on another address, so these answer cross-origin requests, and they are the only
ones on this server that do (`GameCORS` in main.py). That is safe because no cookie is involved:
the game holds a key in its own storage and sends it in a header, and a page that does not have
the key has nothing to borrow.
"""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from database import get_db
from models import PairToken, Rider
from services import game, pairing, ratelimit, settings
from web.crews_api import _handle, _ip, _perr, _rl429

router = APIRouter(prefix="/api/v1/game", tags=["game"])

POSTS_PER_HOUR = 60         # a lap takes four minutes


def _key(request: Request) -> str:
    kind, _, key = (request.headers.get("authorization") or "").partition(" ")
    return key.strip() if kind.lower() == "bearer" else ""


def _limit(key: str, limit: int, what: str) -> None:
    if not ratelimit.hit(key, limit):
        _rl429(key, what)


@router.get("/board")
def get_board(track: int, wheel: str | None = None, limit: int = 50,
              db: Session = Depends(get_db)):
    return {"track": track, "wheel": wheel or None,
            "entries": game.board(db, track, wheel or None, max(1, min(limit, 100)))}


@router.post("/pair")
def pair(request: Request, db: Session = Depends(get_db)):
    """Open a pairing for the game. The same code and the same scan as the crews panel."""
    _limit(f"ps:{_ip(request)}", settings.get_rate_limits(db)["pair_start_per_ip"], "pair_start")
    try:
        p = pairing.start(db, purpose="game")
    except pairing.PairError as e:
        raise _perr(429, e)
    url = f"{str(request.base_url).rstrip('/')}/p/{p['code']}"
    return {**p, "url": url, "qr_rows": pairing.qr_rows(url)}


@router.post("/pair/poll")
def pair_poll(payload: dict, db: Session = Depends(get_db)):
    """The game waits here until the app has said yes, and then gets its key, once.

    The token comes in the body and not in the address, so it is in no access log.
    """
    token = payload.get("token")
    pt = db.get(PairToken, token) if isinstance(token, str) else None
    if pt is not None and pt.purpose != "game":
        raise _perr(410, pairing.PairError("wrong_screen", "That code is not for the game."))
    try:
        res = pairing.poll(db, token if isinstance(token, str) else "")
    except pairing.PairError as e:
        raise _perr(410, e)
    if not res.get("session"):
        return res
    _handle(db, res["store_id"])            # re-mints a handle that must not be published
    return {"status": "paired", "key": res["session"], "rider": game.who(db.get(Rider, res["store_id"]))}


@router.post("/laps")
def post_laps(payload: dict, request: Request, db: Session = Depends(get_db)):
    ws = pairing.session(db, _key(request), scope="game")
    if ws is None:
        raise HTTPException(401, "not_paired")
    _limit(f"gl:{ws.store_id}", POSTS_PER_HOUR, "game_laps")
    laps = payload.get("laps")
    if not isinstance(laps, list) or not laps:
        raise HTTPException(422, json.dumps({"code": "no_laps"}))
    return game.save(db, ws.store_id, payload.get("track"), laps)


@router.post("/signout")
def signout(request: Request, db: Session = Depends(get_db)):
    ws = pairing.session(db, _key(request), scope="game")
    if ws is not None:
        pairing.revoke(db, ws.session_id)
    return {"ok": True}
