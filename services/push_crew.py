"""The crew topics. Registered on import by `services/push.py`.

Every crew topic needs the crew pass: who receives it is worked out when sending, from the
crew the rider is in at that moment, so leaving a crew stops its alerts without the device
having to do anything.
"""
from __future__ import annotations

from models import ClanMember
from services import push


def _active(db, clan_id: str, roles=None) -> list[str]:
    q = db.query(ClanMember.store_id).filter(ClanMember.clan_id == clan_id,
                                             ClanMember.status == "active",
                                             ClanMember.left_at.is_(None))
    if roles:
        q = q.filter(ClanMember.role.in_(roles))
    return [r[0] for r in q.all()]


def _riders(ev: dict, lang: str) -> str:
    return push.counted("crew.rider1", "crew.riders.few", "crew.riders", int(ev["n"]), lang)


def _squares(ev: dict, lang: str) -> str:
    return push.counted("crew.tile1", "crew.tiles.few", "crew.tiles", int(ev["n"]), lang)


JOIN = push.register(push.Topic(
    id="crew:join", label_key="push.topic.crew_join", section="crew", needs_pass=True,
    roles=None,
    recipients=lambda db, ev: [s for s in _active(db, ev["clan_id"]) if s != ev["store_id"]],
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
        crew=ev["taker"], t=_squares(ev, lang))),
    url=lambda ev: f"/#crews/lost/{ev['alert_id']}",
))
