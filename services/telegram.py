"""Telegram integration — announce new riders / first rides and a daily summary.

Config (incl. the bot token) lives in ``data/telegram.json`` (gitignored), NOT in
the dataset DB, so exporting a dataset can never leak the token. Every send is
best-effort: if the integration is disabled, unconfigured, or Telegram is
unreachable, nothing raises into the caller (a rider's registration/ingest is
never blocked or broken by Telegram).

Posts go to a group/supergroup ``chat_id``; an optional ``thread_id`` targets a
forum topic (message_thread_id). All posts are plain text (sendMessage) — rider
avatars are intentionally not attached (the stored 64px images look bad upscaled
to Telegram's photo width).
"""
from __future__ import annotations

import html
import json
import logging
import math
import os
import re
from datetime import datetime, timedelta, timezone

import httpx

import config
from database import SessionLocal

logger = logging.getLogger("eucstats.telegram")

_CONFIG_FILE = config.DATA_DIR / "telegram.json"
_API = "https://api.telegram.org/bot{token}/{method}"
_TIMEOUT = 10.0

# A newline, by codepoint. Writing one into an f-string in this file has produced a
# SyntaxError three times, every time through a shell heredoc that ate the backslash.
NL = chr(10)

_DEFAULTS = {
    "enabled": False,          # master switch — off = nothing posts
    "token": "",
    "chat_id": "",
    "thread_id": "",           # forum topic id ("" = no topic)
    "link_url": "https://eucstats.ried.no",
    "new_rider": True,
    "first_ride": True,
    "new_crew": True,          # a crew was founded
    # "first place takeover" — announce when #1 changes, per category
    "tk_rider": True,          # visible rider leaderboards
    "tk_country": True,        # top country by distance
    "tk_wheel": True,          # top wheel by distance
    "tk_brand": True,          # top brand by distance
    "tk_crew": True,           # the crew holding #1 on the territory board
    # Crew milestones, read off the map after each rebuild. Each is silent the first time it
    # sees a crew, so switching one on does not announce the history that came before it.
    "crew_first": True,        # a crew's ground appears on the map for the first time
    "crew_squares": True,      # a crew crosses 50 / 100 / 250 / 500 ... squares held
    "crew_flip": True,         # a big piece of ground changes hands in one redraw
    "summary_enabled": True,
    "summary_time": "08:00",   # HH:MM in summary_tz
    "summary_tz": "Europe/Oslo",
    "last_summary_date": "",   # ISO date of the last local day already recapped
}


# --- config IO (data/telegram.json) ---------------------------------------

def get_config() -> dict:
    cfg = dict(_DEFAULTS)
    try:
        if _CONFIG_FILE.exists():
            cfg.update(json.loads(_CONFIG_FILE.read_text(encoding="utf-8")))
    except Exception:
        logger.exception("telegram: failed to read config")
    return cfg


def save_config(cfg: dict) -> None:
    merged = dict(_DEFAULTS)
    merged.update(cfg)
    # temp file + rename: written in place, a crash mid-write left a truncated file that
    # get_config reads as defaults, losing the token and every saved setting
    tmp = _CONFIG_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(merged, indent=2), encoding="utf-8")
    os.replace(tmp, _CONFIG_FILE)


def update_config(**fields) -> dict:
    cfg = get_config()
    cfg.update(fields)
    save_config(cfg)
    return cfg


def is_configured(cfg: dict | None = None) -> bool:
    cfg = cfg or get_config()
    return bool(cfg.get("token") and cfg.get("chat_id"))


# --- low-level send (never raises) ----------------------------------------

def _payload(cfg: dict, **extra) -> dict:
    d = {"chat_id": str(cfg["chat_id"]), "parse_mode": "HTML"}
    thread = str(cfg.get("thread_id") or "").strip()
    if thread:
        d["message_thread_id"] = thread
    d.update(extra)
    return d


def _post(url: str, data: dict, files: dict | None = None) -> tuple[bool, str]:
    try:
        with httpx.Client(timeout=_TIMEOUT) as cli:
            r = cli.post(url, data=data, files=files)
        try:
            body = r.json()
        except Exception:
            body = {}
        if r.status_code == 200 and body.get("ok"):
            return True, "sent"
        detail = body.get("description") or f"HTTP {r.status_code}"
        logger.warning("telegram send failed: %s", detail)
        return False, detail
    except Exception as e:                       # network/timeout/etc. — swallow
        logger.warning("telegram send error: %s", e)
        return False, str(e)


def send_message(text: str, cfg: dict | None = None) -> tuple[bool, str]:
    """sendMessage. Returns (ok, detail)."""
    cfg = cfg or get_config()
    if not is_configured(cfg):
        return False, "not configured (needs token + chat_id)"
    url = _API.format(token=cfg["token"], method="sendMessage")
    return _post(url, _payload(cfg, text=text, disable_web_page_preview="true"))


# --- text helpers ----------------------------------------------------------

def _pts(score) -> str:
    """A standing, printed the way the board prints it.

    Scores land on quarters, so the second decimal is 0, 25, 50 or 75 and the one that
    matters is 25: Python's `round` and `format` both go to even there and give 66.2, while
    the JavaScript `toFixed(1)` the site renders with gives 66.3. The recap is read beside
    the board, so it follows the board.
    """
    return format(math.floor(float(score) * 10 + 0.5) / 10, ".1f")


def _esc(s) -> str:
    return html.escape(str(s or ""))


def _flag_emoji(flag) -> str:
    """A 2-letter country code -> regional-indicator emoji; anything else passes through
    (the field may already hold an emoji or be empty)."""
    f = str(flag or "").strip()
    if len(f) == 2 and f.isalpha():
        return "".join(chr(0x1F1E6 + ord(c) - ord("A")) for c in f.upper())
    return f


def _dist(km) -> str:
    """Distance shown both ways for the metric/imperial audience, e.g. '24.2 km (15.0 mi)'."""
    km = round(km or 0, 1)
    return f"{km} km ({round(km * 0.621371, 1)} mi)"


# --- event notifications (called via FastAPI BackgroundTasks) --------------

def notify_new_rider(store_id: str) -> None:
    cfg = get_config()
    if not (cfg.get("enabled") and cfg.get("new_rider") and is_configured(cfg)):
        return
    db = SessionLocal()
    try:
        from models import Rider
        from services import stats
        r = db.get(Rider, store_id)
        if not r or r.deleted_at is not None or not r.consent_public:
            return                                # never out a private/closed rider
        total = stats.global_summary(db).get("riders", 0)
        plural = "rider" if total == 1 else "riders"
        text = (f"🆕 New rider: <b>{_esc(r.display_name)}</b> {_flag_emoji(r.flag)}. "
                f"Now <b>{total}</b> {plural} on EUC Stats!\n{cfg['link_url']}")
        send_message(text, cfg)
    finally:
        db.close()


def notify_first_ride(store_id: str) -> None:
    cfg = get_config()
    if not (cfg.get("enabled") and cfg.get("first_ride") and is_configured(cfg)):
        return
    db = SessionLocal()
    try:
        from models import Rider, Trip
        r = db.get(Rider, store_id)
        if not r or r.deleted_at is not None or not r.consent_public:
            return
        q = db.query(Trip).filter(Trip.rider_store_id == store_id,
                                  Trip.validation_status == "validated")
        if q.count() != 1:                        # only the rider's very first counted ride
            return
        trip = q.first()
        text = (f"🛞 <b>{_esc(r.display_name)}</b> {_flag_emoji(r.flag)} just logged their "
                f"first ride: <b>{_dist(trip.distance_km)}</b>!\n{cfg['link_url']}")
        send_message(text, cfg)
    finally:
        db.close()


def notify_new_crew(clan_id: str) -> None:
    """A crew was founded. The loudest thing that happens in this feature and the one event
    that is nobody's private business: a crew is a public object with a public page.

    The founder is named only if their own rider row is public, the same gate
    `notify_new_rider` applies -- founding a crew is not consent to being announced, and a
    rider who has closed or opted out keeps that either way. The crew is still announced; it
    just arrives without a name attached.
    """
    cfg = get_config()
    if not (cfg.get("enabled") and cfg.get("new_crew") and is_configured(cfg)):
        return
    db = SessionLocal()
    try:
        from models import Clan, Rider
        from services import crews, settings
        if not settings.crews_enabled(db):
            return                            # feature is dark; do not announce into a void
        clan = db.get(Clan, clan_id)
        if not clan or clan.disbanded_at is not None:
            return
        n = crews.counts(db)["crews"]
        plural = "crew" if n == 1 else "crews"
        who = ""
        founder = db.get(Rider, clan.created_by) if clan.created_by else None
        if founder and founder.deleted_at is None and founder.consent_public:
            who = (f", founded by <b>{_esc(founder.display_name)}</b> "
                   f"{_flag_emoji(founder.flag)}")
        link = cfg["link_url"].rstrip("/") + "/c/" + clan.slug
        text = (f"🚩 New crew: <b>{_esc(clan.name)}</b>{who}. "
                f"Now <b>{n}</b> {plural} riding for ground!\n{link}")
        send_message(text, cfg)
    finally:
        db.close()


# --- leaderboard records (new #1) ------------------------------------------

def _board_label(board: str) -> tuple[str, str]:
    """(trophy name, plain description) for a board key, e.g. 'mileage' -> ('Mile Muncher',
    'Most distance ever ridden'). Strips a gated-tier suffix (_b/_s/_m/_l)."""
    base = re.sub(r"_(b|s|m|l)$", "", board)
    try:
        from web import i18n
        return (i18n.EN.get(f"b.{base}.n", base.replace("_", " ").title()),
                i18n.EN.get(f"b.{base}.d", ""))
    except Exception:
        return (base.replace("_", " ").title(), "")


def _group_takeover_text(kind: str, top: dict, old_label: str, cfg: dict) -> str:
    link, name = cfg["link_url"], _esc(top.get("name"))
    if kind == "country":
        return (f"🏆 New top country! {_flag_emoji(top.get('country') or top.get('name'))} "
                f"<b>{name}</b> just overtook {_flag_emoji(old_label)} <b>{_esc(old_label)}</b> "
                f"for #1 by distance.\n{link}")
    if kind == "wheel":
        bpart = f" ({_esc(top.get('brand'))})" if top.get("brand") else ""
        return (f"🏆 New top wheel! 🛞 <b>{name}</b>{bpart} just overtook "
                f"<b>{_esc(old_label)}</b> for #1 by distance.\n{link}")
    return (f"🏆 New top brand! 🛞 <b>{name}</b> just overtook "
            f"<b>{_esc(old_label)}</b> for #1 by distance.\n{link}")


def check_records() -> None:
    """Announce a 'first place takeover' — when #1 changes — per category, each behind its own
    settings toggle:
      • tk_rider:  VISIBLE individual-rider leaderboards (stats.BOARDS minus hidden)
      • tk_country / tk_wheel / tk_brand:  the top country / wheel / brand by total distance
    Only a DIFFERENT holder taking #1 fires (no self-improvement). The per-dataset snapshot lives
    in app_meta; anything first seen (just un-hidden, or just enabled) is recorded silently — no
    launch/reveal spam, no re-fire. Best-effort; called after a validated trip.
    """
    cfg = get_config()
    if not (cfg.get("enabled") and is_configured(cfg)):
        return
    if not any(cfg.get(k) for k in ("tk_rider", "tk_country", "tk_wheel", "tk_brand",
                                    "tk_crew")):
        return
    db = SessionLocal()
    try:
        from services import stats, settings
        from models import Rider
        try:
            prev = json.loads(settings.get_meta(db, "tg_record_holders", "") or "{}")
        except Exception:
            prev = {}
        snap, rider_hits, group_hits = {}, [], []

        # individual rider leaderboards — visible boards only
        if cfg.get("tk_rider"):
            hidden = set(settings.get_hidden(db).get("boards", []))
            for board, fn in stats.BOARDS.items():
                if board in hidden:              # not visible -> don't track (re-show = silent init)
                    continue
                try:
                    entries = fn(db, 1)
                except Exception:
                    continue
                # `id`, not `store_id`: the boards publish the rider's public handle now,
                # because a store_id is proof of identity at pair/confirm and has no business
                # in a payload. The rename landed in this branch and this gate did not, so
                # every board fell through here and no champion message could be sent.
                if not entries or not entries[0].get("id"):
                    continue
                top = entries[0]
                snap[board] = top["id"]
                old = prev.get(board)
                if old is not None and old != top["id"]:
                    rider_hits.append((board, top, old))

        # group standings — top country / wheel / brand by distance
        gfns = {"country": stats.by_country, "wheel": stats.by_wheel, "brand": stats.by_brand}
        for kind, toggle in (("country", "tk_country"), ("wheel", "tk_wheel"), ("brand", "tk_brand")):
            if not cfg.get(toggle):
                continue
            try:
                entries = gfns[kind](db, 1)
            except Exception:
                continue
            if not entries or not entries[0].get("name"):
                continue
            top = entries[0]
            key = "g:" + kind
            snap[key] = top["name"]
            old = prev.get(key)
            if old is not None and old != top["name"]:
                group_hits.append((kind, top, old))

        # The crew holding #1 on the territory board. Snapshotted by SLUG, not by name: the
        # three above key on a name because a country or a wheel model does not get renamed,
        # and a crew does -- on a name this would announce a takeover every time a crew
        # edited its own title, naming it as both the winner and the loser.
        crew_hit = None
        if cfg.get("tk_crew") and settings.crews_enabled(db):
            try:
                from services import territory
                rows = territory.ranking(db, 1)
            except Exception:
                rows = []
            if rows and rows[0].get("slug"):
                ctop, key = rows[0], "g:crew"
                snap[key] = ctop["slug"]
                old_slug = prev.get(key)
                if old_slug is not None and old_slug != ctop["slug"]:
                    crew_hit = (ctop, old_slug)

        settings.set_meta(db, "tg_record_holders", json.dumps(snap))
        db.commit()

        # group a rider's simultaneous new #1s into ONE message — a single big ride can sweep
        # several boards, and we don't want a burst of one post per board for the same rider.
        by_rider: dict = {}
        for board, top, old_sid in rider_hits:
            slot = by_rider.setdefault(top["id"], {"top": top, "hits": []})
            slot["hits"].append((board, old_sid))
        for info in by_rider.values():
            top, hits = info["top"], info["hits"]
            who = f"<b>{_esc(top.get('name'))}</b> {_flag_emoji(top.get('flag'))}"
            if len(hits) == 1:
                board, old_sid = hits[0]
                name, desc = _board_label(board)
                # By handle, not by primary key. Snapshots written before the rename hold
                # store_ids; one of those simply does not resolve here, so the rider who held
                # the board goes unnamed rather than the message claiming the wrong thing.
                oldr = (db.query(Rider).filter(Rider.public_id == old_sid).first()
                        if old_sid else None)
                beat = f", beating <b>{_esc(oldr.display_name)}</b>" if oldr and oldr.display_name else ""
                descpart = f" ({_esc(desc)})" if desc else ""
                text = (f"🏆 New record! {who} is the new <b>{_esc(name)}</b>{descpart}{beat}."
                        f"\n{cfg['link_url']}")
            else:
                titles = ", ".join(f"<b>{_esc(_board_label(b)[0])}</b>" for b, _ in hits)
                text = (f"🏆 {who} just swept {len(hits)} #1 spots: {titles}."
                        f"\n{cfg['link_url']}")
            send_message(text, cfg)

        for kind, top, old_label in group_hits:
            send_message(_group_takeover_text(kind, top, old_label, cfg), cfg)

        if crew_hit:
            ctop, old_slug = crew_hit
            from models import Clan
            beaten = db.query(Clan).filter(Clan.slug == old_slug).first()
            # The crew that lost it is named only if it is still there. A crew that
            # disbanded did not get overtaken, it left -- and the row beneath it moving up
            # is not a takeover worth a trumpet.
            beat = (f', past <b>{_esc(beaten.name)}</b>,'
                    if beaten is not None and beaten.disbanded_at is None else '')
            clink = cfg["link_url"].rstrip("/") + "/c/" + ctop["slug"]
            sq = ctop.get("best_tiles") or 0
            noun = 'square' if sq == 1 else 'squares'
            text = (f"🚩 New top crew! <b>{_esc(ctop.get('name'))}</b>{beat} now holds "
                    f"the biggest patch on the map: <b>{sq}</b> {noun} in one piece."
                    f"\n{clink}")
            send_message(text, cfg)
    finally:
        db.close()



# Where a crew's ground stood at the last redraw, so this can tell a milestone from a number
# that has simply always been there. One row per crew, keyed by SLUG for the same reason the
# takeover snapshot is: a crew renames itself and a primary key does not.
_CREW_STATE = "tg_crew_state"

# Round numbers of squares, in the order they are crossed. Only ever announced upward, and only
# the highest one reached, so a crew that fades back under 100 and climbs again is not a second
# announcement -- the squares a crew holds go DOWN every week it does not ride, and a ladder
# that fired on every crossing would turn ordinary decay into a drumbeat.
_SQUARE_RUNGS = (50, 100, 250, 500, 1000, 2500, 5000)

# How much ground has to change hands in one redraw before it is news. Ten squares is roughly a
# neighbourhood: below that it is the normal give and take at the edge of two patches, which
# happens somewhere on the map nearly every redraw.
FLIP_MIN = 10


def _rung(n: int) -> int:
    """The highest rung at or below n, or 0."""
    hit = 0
    for r in _SQUARE_RUNGS:
        if n >= r:
            hit = r
    return hit


def check_crew_events(db, flips: dict | None = None) -> None:
    """Crew milestones, called by `territory.rebuild` once the new map is written.

    Three things, each behind its own toggle:

      * a crew's ground appearing on the map for the first time -- the 2x2 block that turns a
        name into territory, and the one moment in this feature that happens exactly once per
        crew;
      * a crew crossing a round number of squares held;
      * a big piece of ground changing hands between two crews in one redraw.

    Everything here is measured against a snapshot of the last redraw rather than against the
    rides that caused it, because territory has no history: the map is rewritten wholesale and
    the only record of what it used to say is the one kept here. A crew seen for the first time
    is recorded SILENTLY -- turning one of these on, or founding the feature, must not announce
    everything that already happened.

    Best-effort and never raises: a rebuild that drew the map correctly has done its job
    whether or not a message went out.
    """
    cfg = get_config()
    if not (cfg.get("enabled") and is_configured(cfg)):
        return
    if not any(cfg.get(k) for k in ("crew_first", "crew_squares", "crew_flip")):
        return
    try:
        from services import settings
        from models import Clan
        if not settings.crews_enabled(db):
            return
        try:
            prev = json.loads(settings.get_meta(db, _CREW_STATE, "") or "{}")
        except Exception:
            prev = {}

        live = db.query(Clan).filter(Clan.disbanded_at.is_(None)).all()
        snap, first_hits, rung_hits = {}, [], []
        for c in live:
            best, held = int(c.terr_best_tiles or 0), int(c.terr_tiles or 0)
            was = prev.get(c.slug)
            # A HIGH-WATER mark, not the rung the crew is standing on. Squares go down every
            # week a crew does not ride, so storing the current rung meant a crew that drifted
            # from 51 to 44 and back to 52 passed fifty twice, and would go on passing it every
            # time the weather turned. Once announced, a rung is spent.
            reached = max(_rung(held), int((was or {}).get("r") or 0))
            snap[c.slug] = {"b": best, "t": held, "r": reached}
            if was is None:
                continue                      # first sight of this crew: record, say nothing
            if cfg.get("crew_first") and not was.get("b") and best:
                first_hits.append((c, best, held))
                continue                      # its first patch IS the milestone; not both
            if cfg.get("crew_squares") and reached > int(was.get("r") or 0):
                rung_hits.append((c, reached, held))

        settings.set_meta(db, _CREW_STATE, json.dumps(snap))
        db.commit()

        base = cfg["link_url"].rstrip("/")
        for c, best, held in first_hits:
            sq = _n(best, "square")
            # "9 squares of 53 held", not "of 53 squares held": the noun is already in `sq`
            # two words earlier, and saying it twice is what the rung line below did wrong.
            extra = f" of {held:,} held" if held > best else ""
            send_message(
                f"🚩 <b>{_esc(c.name)}</b> is on the map. Its first patch: "
                f"<b>{sq}</b>{extra}."
                f"{NL}{base}/c/{c.slug}", cfg)

        for c, rung, held in rung_hits:
            # The tail only when it adds something the rung has not already said. A crew that
            # lands exactly on fifty held fifty, and the line read "just passed 50 squares --
            # 50 squares held", which is one number twice and a verb that is wrong on top of
            # it: you do not pass a mark you are standing on. The first-patch branch above has
            # had this guard since it was written; this one never got it.
            extra = f", now on <b>{held:,}</b>" if held > rung else ""
            send_message(
                f"📍 <b>{_esc(c.name)}</b> just hit <b>{rung}</b> squares{extra}."
                f"{NL}{base}/c/{c.slug}", cfg)

        if cfg.get("crew_flip") and flips:
            _announce_flip(db, flips, cfg, base)
    except Exception:
        logger.exception("telegram: crew events failed")
    # no finally/close: the caller owns this session


def _n(n: int, noun: str) -> str:
    return f"{n:,} {noun}" + ("" if n == 1 else "s")


def _announce_flip(db, flips: dict, cfg: dict, base: str) -> None:
    """The single biggest piece of ground that changed hands, if it is big enough.

    One message, not one per pair: a redraw that moves a frontier moves it in several places at
    once, and a crew that has just lost a neighbourhood does not need five notifications about
    it. `flips` is {(loser_id, winner_id): squares} from the rebuild, which is the only place
    the two maps exist side by side.
    """
    from models import Clan
    pair, n = max(flips.items(), key=lambda kv: kv[1])
    if n < FLIP_MIN:
        return
    lost_by, won_by = pair
    winner = db.get(Clan, won_by) if won_by else None
    if winner is None or winner.disbanded_at is not None:
        return
    loser = db.get(Clan, lost_by) if lost_by else None
    # Ground taken off a crew that has since disbanded is not a takeover, and unclaimed ground
    # being claimed is just a crew riding -- neither is the story this message tells.
    if loser is None or loser.disbanded_at is not None:
        return
    send_message(
        f"⚔️ <b>{_esc(winner.name)}</b> took <b>{_n(n, 'square')}</b> off "
        f"<b>{_esc(loser.name)}</b> in one redraw."
        f"{NL}{base}/c/{winner.slug}", cfg)


# --- daily summary ---------------------------------------------------------

def _zone(name: str):
    from zoneinfo import ZoneInfo
    return ZoneInfo(name)


def _local_day_range_utc(tz_name: str, the_date) -> tuple[datetime, datetime]:
    """[start, end) of a local calendar day, as naive UTC datetimes (DB columns are naive UTC)."""
    tz, utc = _zone(tz_name), _zone("UTC")
    start_local = datetime(the_date.year, the_date.month, the_date.day, tzinfo=tz)
    end_local = start_local + timedelta(days=1)
    return (start_local.astimezone(utc).replace(tzinfo=None),
            end_local.astimezone(utc).replace(tzinfo=None))


def _trip_zone(tz_value, fallback: str):
    """The zone a trip was ridden in. Ingest stores either an IANA name ("America/New_York")
    or, when the app sent no zone, the raw tz_offset_min as a string ("-240")."""
    s = str(tz_value or "").strip()
    if s:
        try:
            return _zone(s)
        except Exception:
            pass
        try:
            return timezone(timedelta(minutes=int(float(s))))
        except (TypeError, ValueError):
            pass
    return _zone(fallback)


def _local_day(start_utc, tz_value, fallback: str):
    """The rider's own calendar date for a trip (DB times are naive UTC)."""
    return start_utc.replace(tzinfo=_zone("UTC")).astimezone(
        _trip_zone(tz_value, fallback)).date()


def day_trips(db, the_date, cfg: dict) -> list:
    """Validated trips whose LOCAL day is `the_date`, wherever the rider was.

    The recap used to take one UTC window from the site's timezone and apply it to
    everyone. Riders here span UTC+8 to UTC-6, so a New York evening ride landed in the
    next day's recap and a single evening could be split across two posts. Each trip
    records its own zone, so bucket by that instead.

    The candidate window is widened by a day either side to cover every offset on earth
    (UTC-12..UTC+14); the exact test is then done per trip.
    """
    from models import Trip
    tz_name = cfg.get("summary_tz") or "Europe/Oslo"
    lo = datetime(the_date.year, the_date.month, the_date.day) - timedelta(days=1)
    hi = lo + timedelta(days=3)
    rows = db.query(Trip).filter(
        Trip.start_utc >= lo, Trip.start_utc < hi,
        Trip.start_utc.isnot(None),
        Trip.validation_status == "validated").all()
    return [t for t in rows if _local_day(t.start_utc, t.tz, tz_name) == the_date]


def day_distance_km(db, the_date, cfg: dict) -> float:
    return round(sum(t.distance_km or 0.0 for t in day_trips(db, the_date, cfg)), 1)


def daily_summary_text(db, recap_date, cfg: dict) -> str | None:
    """Recap of one local day. Returns None for a silent day (no new riders and no rides)."""
    from sqlalchemy import func
    from models import Rider, Trip
    from services import stats
    start, end = _local_day_range_utc(cfg.get("summary_tz") or "Europe/Oslo", recap_date)

    # New riders are a site-level count, so they keep the site's day. Rides are bucketed by
    # the rider's own day: see [day_trips].
    new_riders = db.query(func.count(Rider.store_id)).filter(
        Rider.created_at >= start, Rider.created_at < end,
        Rider.deleted_at.is_(None), Rider.consent_public.is_(True)).scalar() or 0
    trips = day_trips(db, recap_date, cfg)
    trips_n = len(trips)
    km = round(sum(t.distance_km or 0.0 for t in trips), 1)
    if new_riders == 0 and trips_n == 0:
        return None

    top_line = ""
    per_rider = {}
    for tr_ in trips:                             # same day definition as the totals above
        per_rider[tr_.rider_store_id] = per_rider.get(tr_.rider_store_id, 0.0) + (tr_.distance_km or 0.0)
    rows = sorted(per_rider.items(), key=lambda kv: kv[1], reverse=True)
    for sid, d in rows:                           # first public, non-deleted rider wins
        tr = db.get(Rider, sid)
        if tr and tr.deleted_at is None and tr.consent_public:
            top_line = (f"\n🏆 Top rider: <b>{_esc(tr.display_name)}</b> "
                        f"{_flag_emoji(tr.flag)} · {_dist(d)}")
            break

    # Crews, on their own two lines, with a blank line either side: without it the counts
    # run straight on from the all-time totals and two unrelated things read as one list.
    #
    # The icon is a red flag on a post, not U+1F3F4. That one is the base codepoint the
    # regional flag sequences are built from, so alone it renders as a muddy dark pennant
    # that all but disappears on a dark theme. Erwin: "it is a black flag that looks weird".
    #
    # Crews, on their own two lines. They used to ride along on the end of the all-time line
    # as "· 14 crews (62 riders)", which put a whole second leaderboard in a parenthesis
    # behind the country count -- and said nothing about the thing the feature is actually
    # about, which is ground. Erwin: "can we split the crew info into a new line".
    #
    # Left off entirely when the feature is dark or nobody has founded one, because
    # "0 crews, 0 riders" is a line about nothing. The second line needs a crew that actually
    # holds something: a board of names holding no squares has no leader to name, and
    # `champions` returns an empty top in exactly that case.
    crew_lines = ""
    try:
        from services import crews as _crews, settings as _settings
        if _settings.crews_enabled(db):
            cc = _crews.counts(db)
            if cc["crews"]:
                crew_lines = (
                    NL + NL + "🚩 Crews: <b>" + str(cc["crews"]) + "</b> "
                    + ("crew" if cc["crews"] == 1 else "crews") + " · "
                    + str(cc["riders"]) + " "
                    + ("rider" if cc["riders"] == 1 else "riders") + " · <b>"
                    + format(cc["squares"], ",") + "</b> "
                    + ("square" if cc["squares"] == 1 else "squares") + " held")
                lead = (_crews.champions(db, 1).get("top") or [None])[0]
                if lead:
                    crew_lines += (NL + "👑 <b>" + _esc(lead["name"])
                                   + "</b> leads on <b>" + _pts(lead["score"])
                                   + "</b> points")
    except Exception:
        pass

    g = stats.global_summary(db)
    tot_r, tot_t = g.get("riders", 0), g.get("trips", 0)
    tot_c = g.get("countries", 0)
    # full weekday + day + full month, e.g. "Sunday 12 July" (no zero-padding on the day)
    head = (f"📊 <b>EUC Stats · {recap_date.strftime('%A')} {recap_date.day} "
            f"{recap_date.strftime('%B')}</b>")
    yday = (f"\nYesterday: <b>{new_riders}</b> new {'rider' if new_riders == 1 else 'riders'} · "
            f"<b>{trips_n}</b> {'ride' if trips_n == 1 else 'rides'} · <b>{_dist(km)}</b>")
    alltime = (f"\nAll-time: {tot_r} {'rider' if tot_r == 1 else 'riders'} · "
               f"{tot_t} {'ride' if tot_t == 1 else 'rides'} · {_dist(g.get('total_km', 0))} · "
               f"{tot_c} {'country' if tot_c == 1 else 'countries'}")
    return (head + yday + top_line + alltime + crew_lines
            + NL + NL + "👉 " + cfg["link_url"])


def run_daily_if_due() -> None:
    """Called periodically by the app loop. Posts yesterday's recap once per day, at/after
    summary_time in summary_tz. Restart-safe (persists last_summary_date) and DST-safe."""
    cfg = get_config()
    if not (cfg.get("enabled") and cfg.get("summary_enabled") and is_configured(cfg)):
        return
    try:
        now_local = datetime.now(_zone(cfg.get("summary_tz") or "Europe/Oslo"))
    except Exception:                             # bad/missing tz database — skip quietly
        logger.warning("telegram: unknown timezone %r", cfg.get("summary_tz"))
        return
    try:
        hh, mm = (int(x) for x in str(cfg.get("summary_time") or "08:00").split(":", 1))
    except Exception:
        hh, mm = 8, 0
    if (now_local.hour, now_local.minute) < (hh, mm):
        return                                    # not time yet today
    recap_date = now_local.date() - timedelta(days=1)
    if cfg.get("last_summary_date") == recap_date.isoformat():
        return                                    # already handled today

    db = SessionLocal()
    try:
        text = daily_summary_text(db, recap_date, cfg)
    finally:
        db.close()
    if text:                                      # None => silent day; still mark done
        ok, _ = send_message(text, cfg)
        if not ok:
            return                                # left due: the next tick tries again
    update_config(last_summary_date=recap_date.isoformat())
