"""The crew topics. Registered on import by `services/push.py`.

Every crew topic needs the crew pass: who receives it is worked out when sending, from the
crew the rider is in at that moment, so leaving a crew stops its alerts without the device
having to do anything.
"""
from __future__ import annotations

import logging

from models import ClanMember
from services import push

_log = logging.getLogger("eucstats.push")


def _active(db, clan_id: str, roles=None) -> list[str]:
    q = db.query(ClanMember.store_id).filter(ClanMember.clan_id == clan_id,
                                             ClanMember.status == "active",
                                             ClanMember.left_at.is_(None))
    if roles:
        q = q.filter(ClanMember.role.in_(roles))
    return [r[0] for r in q.all()]


def _riders(ev: dict, lang: str) -> str:
    return push.counted("crew.rider1", "crew.riders.few", "crew.riders", int(ev["n"]), lang)


JOIN = push.register(push.Topic(
    id="crew:join", label_key="push.topic.crew_join", section="crew", needs_pass=True,
    roles=None,
    # Not the rider who joined, nor the leader or officer who let them in: both already know.
    recipients=lambda db, ev: [s for s in _active(db, ev["clan_id"])
                               if s not in (ev["store_id"], ev.get("by"))],
    render=lambda ev, lang: (ev["crew"], push.text("push.crew.join.body", lang,
                                                   name=ev["name"], r=_riders(ev, lang))),
    url=lambda ev: f"/#crews/mine/rider/{ev['handle']}",
))

REQUEST = push.register(push.Topic(
    id="crew:request", label_key="push.topic.crew_request", section="crew", needs_pass=True,
    roles=("leader", "officer"),
    recipients=lambda db, ev: _active(db, ev["clan_id"], roles=("leader", "officer")),
    render=lambda ev, lang: (ev["crew"], push.text("push.crew.request.body", lang,
                                                   name=ev["name"])),
    url=lambda ev: "/#crews/mine/requests",
))

LOST = push.register(push.Topic(
    id="crew:lost", label_key="push.topic.crew_lost", section="crew", needs_pass=True,
    roles=None,
    recipients=lambda db, ev: _active(db, ev["clan_id"]),
    render=lambda ev, lang: (ev["crew"], push.text(
        "push.crew.lost.body.others" if ev.get("others") else "push.crew.lost.body", lang,
        crew=ev["taker"], n=int(ev["n"]))),
    url=lambda ev: f"/#crews/lost/{ev['alert_id']}",
))


# --- squares taken ---------------------------------------------------------------------

LOST_QUIET_S = 6 * 3600     # at most one "squares taken" alert per crew in this long
MAX_TILES = 300             # tiles kept behind one alert, for the map a tap opens
KEEP_ALERTS = 50            # alert ids kept; older ones are deleted

_SNAPSHOT = "push_members_snapshot"
_STATE = "push_lost_state"
_ALERTS = "push_alert_ids"


def _now() -> float:
    import time
    return time.time()


def _members(db) -> dict[str, str]:
    rows = (db.query(ClanMember.store_id, ClanMember.clan_id)
            .filter(ClanMember.status == "active", ClanMember.left_at.is_(None)).all())
    return {s: c for s, c in rows}


def _json_meta(db, key: str, default):
    import json
    from services import settings
    try:
        return json.loads(settings.get_meta(db, key, "") or "null") or default
    except Exception:
        return default


def _set_json_meta(db, key: str, value) -> None:
    import json
    from services import settings
    settings.set_meta(db, key, json.dumps(value, separators=(",", ":")))


def _ridden_only(acc: dict, lost: dict, prev: dict, now: dict) -> dict[str, dict[str, list]]:
    """Drop the squares that changed hands because riders changed crews.

    A mover is anyone whose crew differs from the last redraw's snapshot (joining and leaving
    count). A square is left out when a mover rode it for the winner, or a mover who used to
    be in the losing crew rode it at all. A square nobody rode (filled in or bridged by the
    map) has no riders to check, so it is left out whenever the two crews involved gained or
    lost anyone since the last redraw: a membership change must never read as a takeover.
    """
    movers = {s for s in set(prev) | set(now) if prev.get(s) != now.get(s)}
    touched = {prev.get(s) for s in movers} | {now.get(s) for s in movers}
    out: dict[str, dict[str, list]] = {}
    for loser, by_winner in lost.items():
        for winner, tiles in by_winner.items():
            keep = []
            for tile in tiles:
                cell = acc.get(tile)
                if cell is None:
                    if loser in touched or winner in touched:
                        continue
                else:
                    if movers & set((cell.get(winner) or [0, set()])[1]):
                        continue
                    if any(prev.get(s) == loser and s in rs
                           for _, (_, rs) in cell.items() for s in movers):
                        continue
                keep.append(tile)
            if keep:
                out.setdefault(loser, {})[winner] = keep
    return out


def _store_alert(db, crew: str, slug: str, tiles: list) -> str:
    import secrets
    from models import Meta
    alert_id = secrets.token_urlsafe(9)
    _set_json_meta(db, f"push_alert:{alert_id}", {"crew": crew, "slug": slug, "tiles": tiles})
    ids = _json_meta(db, _ALERTS, []) + [alert_id]
    for old in ids[:-KEEP_ALERTS]:
        row = db.get(Meta, f"push_alert:{old}")
        if row is not None:
            db.delete(row)
    db.commit()
    _set_json_meta(db, _ALERTS, ids[-KEEP_ALERTS:])
    return alert_id


def alert(db, alert_id: str) -> dict | None:
    """What a "squares taken" tap shows: the taking crew, the losing crew's slug, the tiles."""
    if not alert_id or len(alert_id) > 40:
        return None
    v = _json_meta(db, f"push_alert:{alert_id}", None)
    return v if isinstance(v, dict) else None


def crew_squares_lost(db, acc: dict, lost_tiles: dict) -> int:
    """Called by `territory.rebuild` with this redraw's `{loser: {winner: [tiles]}}`.

    Adds ridden losses to each losing crew's pending total, and sends one alert per crew once
    its quiet period is over. The first call (no snapshot yet: a fresh deploy, a dataset
    switch) only records who is in which crew. Returns the number of alerts published.
    """
    from models import Clan
    now_members = _members(db)
    prev = _json_meta(db, _SNAPSHOT, None)
    _set_json_meta(db, _SNAPSHOT, now_members)
    if prev is None:
        return 0
    state = _json_meta(db, _STATE, {})
    for loser, by_winner in _ridden_only(acc, lost_tiles, prev, now_members).items():
        st = state.setdefault(loser, {"last_sent": 0, "pending": {}, "tiles": []})
        for winner, tiles in by_winner.items():
            st["pending"][winner] = st["pending"].get(winner, 0) + len(tiles)
            room = MAX_TILES - len(st["tiles"])
            if room > 0:
                st["tiles"].extend(tiles[:room])
    t = _now()
    sent = 0
    for loser, st in state.items():
        total = sum(st["pending"].values())
        if not total or t - st.get("last_sent", 0) < LOST_QUIET_S:
            continue
        lc = db.get(Clan, loser)
        top = max(st["pending"].items(), key=lambda kv: kv[1])[0]
        wc = db.get(Clan, top)
        if lc is not None and lc.disbanded_at is None and wc is not None:
            try:
                alert_id = _store_alert(db, wc.name, lc.slug, st["tiles"])
                push.publish(db, "crew:lost", {"clan_id": loser, "slug": lc.slug,
                                               "crew": lc.name, "taker": wc.name, "n": total,
                                               "others": len(st["pending"]) > 1,
                                               "alert_id": alert_id})
            except Exception:
                # Keep this crew's count and leave its quiet period unstarted: the next
                # redraw tries again. The other crews, and the saved state, go on.
                db.rollback()
                _log.exception("push: squares-taken alert failed for a crew")
                continue
            sent += 1
        st.update(last_sent=t, pending={}, tiles=[])
    _set_json_meta(db, _STATE, state)
    return sent
