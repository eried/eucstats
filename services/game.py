"""Lap times from EUC Game, the browser game (https://github.com/eried/eucgame).

A rider signs in with the crew pass, the way the crews panel does, and the game may then keep
one row per road and wheel: the best lap. It gets a session of its own scope, `game`, so what
it holds can post laps and nothing else. It cannot open the crews panel, and a crews session
cannot post laps.

What this can and cannot promise
--------------------------------
The game runs in the browser of the person who wants the good time, so a lap can be invented,
and no check here changes that. What the checks do is throw out the lazy inventions: the time
at every hundred metres comes with the lap, and those have to be a ride somebody could have
had. A rider who takes the trouble to fake one well is a case for the ban list, which this
board respects like every other one.
"""
from __future__ import annotations

import re

from sqlalchemy import or_

from models import GameLap, Rider, publishable_handle, utcnow
from services import settings

SPLIT_M = 100.0
TOP_MS = 45.0           # over one hundred metres. The fastest wheel in the game stops at 41.6
MEAN_MS = 32.0          # over the whole lap. The game's own rider, alone on the road, does 22
START_S = 3.5           # the first hundred metres from a standstill: the fastest wheel needs 4.9
ROAD_M = (2000, 20000)  # a lap on any road the game may ever have
LAST_BIT_S = 90.0       # from the last full hundred metres to the line
MAX_LAPS = 30           # in one post: one per wheel, and there are twelve
_WHEEL = re.compile(r"[a-z0-9_-]{2,20}")


def problem(track, lap) -> str | None:
    """Why this lap is not kept, or None if it is fine."""
    if not isinstance(lap, dict):
        return "bad_lap"
    wheel, ms, falls, splits = (lap.get(k) for k in ("wheel", "time_ms", "falls", "splits"))
    if not _int(track, 1, 999) or not isinstance(wheel, str) or not _WHEEL.fullmatch(wheel):
        return "bad_lap"
    if not _int(ms, 1, 3_600_000) or not _int(falls, 0, 999) or not isinstance(splits, list):
        return "bad_lap"
    if not ROAD_M[0] / SPLIT_M <= len(splits) <= ROAD_M[1] / SPLIT_M:
        return "bad_splits"
    if not all(_int(t, 1, ms) for t in splits):
        return "bad_splits"
    if splits[0] < START_S * 1000 or ms - splits[-1] > LAST_BIT_S * 1000:
        return "bad_splits"
    if ms < len(splits) * SPLIT_M / MEAN_MS * 1000:
        return "too_fast"
    least = SPLIT_M / TOP_MS * 1000
    if any(b - a < least for a, b in zip(splits, splits[1:])):
        return "too_fast"
    return None


def _int(v, lo: int, hi: int) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi


def save(db, store_id: str, track: int, laps: list) -> dict:
    """Keep every lap that is a rider's best on its wheel. Says which ones were not kept."""
    saved, refused = 0, {}
    for lap in laps[:MAX_LAPS]:
        why = problem(track, lap)
        if why:
            refused[str(lap.get("wheel") if isinstance(lap, dict) else "?")[:20]] = why
            continue
        row = db.get(GameLap, (store_id, track, lap["wheel"]))
        if row is None:
            row = GameLap(store_id=store_id, track=track, wheel=lap["wheel"])
            db.add(row)
        elif row.time_ms <= lap["time_ms"]:
            continue
        row.time_ms, row.falls, row.ridden_at = lap["time_ms"], lap["falls"], utcnow()
        saved += 1
    db.commit()
    return {"saved": saved, "refused": refused}


def board(db, track: int, wheel: str | None = None, limit: int = 50) -> list[dict]:
    """The fastest riders on a road, one row each: on one wheel, or on whichever they were
    quickest. Left out, as on every other board: closed accounts, banned riders and anyone who
    keeps their numbers private."""
    q = (db.query(GameLap, Rider).join(Rider, Rider.store_id == GameLap.store_id)
         .filter(GameLap.track == track, Rider.deleted_at.is_(None),
                 or_(Rider.consent_public.is_(None), Rider.consent_public.is_(True))))
    if wheel:
        q = q.filter(GameLap.wheel == wheel)
    out, seen, banned = [], set(), settings.banned(db)
    for lap, r in q.order_by(GameLap.time_ms, GameLap.ridden_at).yield_per(200):
        if r.store_id in seen or r.store_id in banned or not publishable_handle(r.public_id):
            continue
        seen.add(r.store_id)
        out.append({**who(r), "wheel": lap.wheel, "time_ms": lap.time_ms, "falls": lap.falls})
        if len(out) >= limit:
            break
    return out


def who(r: Rider) -> dict:
    """What the board publishes about a rider. Never the store_id: it is their password."""
    return {"id": r.public_id, "name": r.display_name, "flag": r.flag,
            "has_avatar": bool(r.avatar_png)}
