"""Public + ingest API (/api/v1)."""
from __future__ import annotations

import base64
import json
import re
import threading
import time

from fastapi import (APIRouter, BackgroundTasks, Depends, File, Form, HTTPException,
                     Request, UploadFile)
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

import config
from database import get_db
from services import health, ratelimit, sandbox, settings, stats
from services.identity import (ChangeNotAllowed, IdentityService, InvalidAvatar, InvalidName,
                               clean_display_name, name_taken)
from services.ingest import IngestError, IngestService

router = APIRouter(prefix="/api/v1", tags=["api"])


def _client_ip(request: Request) -> str:
    from services.ratelimit import client_ip
    return client_ip(request)


# --- riders / profile ---

@router.post("/riders")
def register_rider(payload: dict, request: Request, background_tasks: BackgroundTasks,
                   db: Session = Depends(get_db)):
    store = payload.get("store_id")
    if not store or not payload.get("display_name"):
        raise HTTPException(400, "store_id and display_name are required")
    if settings.sandbox_enabled():                 # deterministic test responses for QA
        c = sandbox.case(store)
        if c:
            _, status, pl, _d = c
            if status == 201:
                return {"store_id": store, "display_name": payload["display_name"],
                        "flag": payload.get("flag"), "has_avatar": False,
                        "banned": False, "ban_reason": None, "sandbox": True}
            raise HTTPException(status, pl)
    svc = IdentityService(db)
    existing = svc.repo.get(store)
    if existing is not None and existing.deleted_at is not None:
        # a closed account cannot be revived by re-registering the same store_id
        raise HTTPException(403, "This account was closed and can't be reopened")
    is_new = existing is None
    name = payload["display_name"]
    if is_new:
        # rate-limit only the creation of NEW accounts (re-registering an existing
        # store_id is idempotent). Pre-account the only signal we have is the IP.
        rl = settings.get_rate_limits(db)
        if not ratelimit.hit(f"rc:{_client_ip(request)}", rl["rider_create_per_ip"]):
            raise HTTPException(429, "rate_limited:rider_create")
        # validate + enforce a unique display name. Re-registration keeps the existing
        # name (upsert ignores this field), so these rules only apply to new accounts.
        try:
            name = clean_display_name(name)
        except InvalidName as e:
            raise HTTPException(422, str(e))
        if name_taken(db, name):
            raise HTTPException(409, "That display name is already taken")
    avatar = None
    if payload.get("avatar_png_base64"):
        try:
            avatar = base64.b64decode(payload["avatar_png_base64"])
        except Exception:
            raise HTTPException(400, "avatar_png_base64 is not valid base64")
    try:
        svc.register(store, payload.get("platform", "google_play"), name,
                     _clean_flag(payload.get("flag")), avatar,
                     bool(payload.get("consent_public", True)))
    except InvalidAvatar as e:
        raise HTTPException(422, str(e))
    if is_new:                                   # announce the join to Telegram (best-effort, off by default)
        from services import telegram
        background_tasks.add_task(telegram.notify_new_rider, store)
    return svc.get_profile(store)


_FLAG = re.compile(r"[A-Za-z]{2}(-[A-Za-z]{2,3})?")


def _clean_flag(v):
    """A country code (or a region like gb-sct), or no flag. The page builds an <img> from it,
    and it used to be stored as sent, so a flag could carry markup to every rider who saw it.
    Anything else becomes no flag rather than a refusal, so an odd app build still registers."""
    return v if isinstance(v, str) and _FLAG.fullmatch(v) else None


_INGEST_LOCK = threading.Lock()


def _ingest_one(db, meta_obj, raw):
    with _INGEST_LOCK:
        return IngestService(db).handle(meta_obj, raw)


@router.get("/riders/{store_id}")
def get_rider(store_id: str, db: Session = Depends(get_db)):
    p = IdentityService(db).get_profile(store_id)
    if p is None:
        raise HTTPException(404, "rider not found")
    return p


@router.get("/riders/{store_id}/card")
def get_rider_card(store_id: str, db: Session = Depends(get_db)):
    """Personal stats card (profile + aggregates + ranks) for the app's rider card."""
    card = stats.rider_card(db, store_id)
    if card is None:
        raise HTTPException(404, "rider not found")
    return card


@router.patch("/riders/{store_id}")
def patch_rider(store_id: str, payload: dict, db: Session = Depends(get_db)):
    svc = IdentityService(db)
    changes = []
    if "display_name" in payload:
        try:
            nm = clean_display_name(payload["display_name"])
        except InvalidName as e:
            raise HTTPException(422, str(e))
        if name_taken(db, nm, exclude_store_id=store_id):
            raise HTTPException(409, "That display name is already taken")
        changes.append(("name", nm))
    if "flag" in payload:
        changes.append(("flag", _clean_flag(payload["flag"])))
    if "avatar_png_base64" in payload:
        try:
            changes.append(("avatar", base64.b64decode(payload["avatar_png_base64"])))
        except Exception:
            raise HTTPException(400, "avatar_png_base64 is not valid base64")
    try:
        for field, value in changes:
            svc.update(store_id, field, value)
    except ChangeNotAllowed as e:
        raise HTTPException(429, str(e))
    except InvalidAvatar as e:
        raise HTTPException(422, str(e))
    except KeyError:
        raise HTTPException(404, "rider not found")
    p = svc.get_profile(store_id)
    if p is None:
        raise HTTPException(404, "rider not found")
    return p


@router.delete("/riders/{store_id}")
def delete_rider(store_id: str, db: Session = Depends(get_db)):
    IdentityService(db).delete(store_id)
    return {"deleted": store_id}


@router.get("/riders/{store_id}/export")
def export_rider(store_id: str, db: Session = Depends(get_db)):
    p = IdentityService(db).export(store_id)
    if p is None:
        raise HTTPException(404, "rider not found")
    return p


@router.get("/riders/{rider_id}/avatar")
def get_avatar(rider_id: str, db: Session = Depends(get_db)):
    """Avatar by public handle, or by store_id for the app's own use.

    The public page only ever has the handle now. The app still addresses riders by the
    store_id it holds, and both land here, so no existing client breaks.
    """
    from models import Rider
    r = db.query(Rider).filter(Rider.public_id == rider_id).first()
    if r is None:
        r = IdentityService(db).repo.get(rider_id)
    if not r or not r.avatar_png:
        raise HTTPException(404, "no avatar")
    return Response(content=r.avatar_png, media_type="image/png")


# --- public leaderboards / map / records ---

@router.get("/i18n/{loc}")
def i18n_locale(loc: str):
    """One locale's translation table — lazy-loaded by the public page so it can ship
    only English + the visitor's language and fetch any other on demand."""
    from web import i18n
    if loc == "zh-Hant":     # the code Traditional Chinese had before it matched the app's
        from fastapi.responses import RedirectResponse
        return RedirectResponse("/api/v1/i18n/zh-TW", status_code=308)
    table = i18n.locale_table(loc)
    if table is None:
        raise HTTPException(404, "unknown locale")
    return table


def _admin_session(request: Request) -> bool:
    """A signed-in admin gets incognito entries with the identity still attached, so the
    panel's eye toggle can show either view. Everyone else never receives it at all."""
    try:
        # Both factors. The code alone set admin_auth, and that was enough to see who is
        # behind every incognito entry without the phone.
        from services import adminauth
        return adminauth.is_authenticated(request)
    except Exception:
        return False


@router.get("/leaderboards/{board}")
def leaderboard(board: str, request: Request, limit: int = 50, db: Session = Depends(get_db)):
    fn = stats.BOARDS.get(board)
    if fn is None:
        raise HTTPException(404, f"unknown board: {board}")
    n = max(1, min(limit, 200))          # SQLite reads LIMIT -1 as no limit at all
    if board == "speed":                        # the only board that can carry incognito rows
        return {"board": board, "entries": fn(db, n, reveal=_admin_session(request))}
    return {"board": board, "entries": fn(db, n)}


@router.get("/countries")
def list_countries(db: Session = Depends(get_db)):
    return stats.countries(db)


@router.get("/records")
def list_records(request: Request, db: Session = Depends(get_db)):
    return stats.records(db, reveal=_admin_session(request))


@router.get("/map/cells")
def map_cells(zoom: float = 0.1, db: Session = Depends(get_db)):
    return stats.map_cells(db, zoom)


@router.get("/stats/summary")
def stats_summary(db: Session = Depends(get_db)):
    return stats.global_summary(db)


@router.get("/stats/versions")
def stats_versions(db: Session = Depends(get_db)):
    return stats.version_stats(db)


@router.get("/groups/brand/{brand}/flow")
def brand_flow(brand: str, db: Session = Depends(get_db)):
    return stats.brand_flow(db, brand)


@router.get("/groups/{kind}")
def groups(kind: str, db: Session = Depends(get_db)):
    fns = {"brand": stats.by_brand, "wheel": stats.by_wheel, "country": stats.by_country}
    fn = fns.get(kind)
    if fn is None:
        raise HTTPException(404, f"unknown group: {kind}")
    out = {"kind": kind, "entries": fn(db, 50)}
    if kind == "country":
        # Real top speeds that cannot be shown against a country name; see
        # stats.anon_country_speeds. Served separately so the pairing is not in the payload.
        out["anon_speed"] = stats.anon_country_speeds(db)
    return out


@router.get("/champions")
def all_champions(db: Session = Depends(get_db)):
    return stats.champions(db)


@router.get("/champions/weekly")
def weekly_champion(db: Session = Depends(get_db)):
    from models import LeaderboardSnapshot
    snap = (db.query(LeaderboardSnapshot)
            .filter_by(period_type="week", board="distance")
            .order_by(LeaderboardSnapshot.period_key.desc()).first())
    return snap.payload if snap else {"champion": None, "top": []}


# --- trip status / ingest ---

@router.get("/trips/{trip_uuid}")
def trip_status(trip_uuid: str, db: Session = Depends(get_db)):
    """Current verdict for one trip, so the app can refresh a ride it was told was held.

    Without this the upload response was the app's only look at a verdict, and it never
    expired: a trip an admin later approved stayed "under review" on the phone forever,
    while already counting on the leaderboards. Re-uploading doesn't help either — the same
    trip_uuid hits the dedupe and returns the same status.

    Deliberately narrow: verdict, distance and any flag reasons (all of which the upload
    response already returns), and nothing about who rode where. A trip_uuid is unguessable,
    but this must not become a way to look up a rider or a location.
    """
    from models import Trip
    t = db.get(Trip, trip_uuid)
    if t is None:
        raise HTTPException(404, "trip not found")
    from services.ingest import _verdict
    return {"trip_uuid": t.trip_uuid,
            "validation_status": t.validation_status,
            "verdict": _verdict(t.validation_status),
            "distance_km": round(t.distance_km, 3) if t.distance_km is not None else None,
            "reasons": list(t.flag_reasons or [])}


@router.post("/trips")
async def upload_trip(request: Request, background_tasks: BackgroundTasks,
                      meta: str = Form(...), trip: UploadFile = File(...),
                      db: Session = Depends(get_db)):
    try:
        meta_obj = json.loads(meta)
    except Exception:
        raise HTTPException(400, "meta is not valid JSON")
    if not isinstance(meta_obj, dict):
        raise HTTPException(400, "meta must be a JSON object")
    if settings.sandbox_enabled():                 # deterministic test responses for QA
        c = sandbox.case(meta_obj.get("store_id"))
        if c:
            _, status, pl, _d = c
            if status == 201:
                return JSONResponse({"trip_uuid": meta_obj.get("trip_uuid") or "sandbox-trip",
                                     "validation_status": pl, "verdict": sandbox.VERDICT[pl],
                                     "duplicate": False, "sandbox": True}, status_code=201)
            raise HTTPException(status, pl)
    # flood guard: cap uploads per rider and per IP per hour (0 disables)
    rl = settings.get_rate_limits(db)
    store = meta_obj.get("store_id") or "?"
    if not isinstance(store, str):
        store = "?"                      # refused by the ingest below; this only keys the limits
    if not ratelimit.hit(f"tr:{store}", rl["trip_per_rider"]):
        raise HTTPException(429, "rate_limited:trip_per_rider")
    if not ratelimit.hit(f"ti:{_client_ip(request)}", rl["trip_per_ip"]):
        raise HTTPException(429, "rate_limited:trip_per_ip")
    raw = await trip.read()
    if len(raw) > config.MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(413, "trip file too large")
    t0 = time.perf_counter()
    try:
        # In a worker thread, not on the event loop: parsing and summarising a long ride takes
        # seconds, and on the loop every other request on the site waited for it. One upload
        # at a time, because the aggregates are read, changed and written back.
        result = await run_in_threadpool(_ingest_one, db, meta_obj, raw)
    except IngestError as e:
        tid = meta_obj.get("trip_uuid")
        health.log_ingest(str(store)[:128], tid[:128] if isinstance(tid, str) else "?",
                          "error:" + e.detail,
                          ms=(time.perf_counter() - t0) * 1000, size=len(raw))
        raise HTTPException(e.code, e.detail)
    health.log_ingest(store, result.get("trip_uuid"), result.get("validation_status"),
                      dist=result.get("distance_km"), reasons=result.get("reasons"),
                      dup=result.get("duplicate", False),
                      ms=(time.perf_counter() - t0) * 1000, size=len(raw))
    if result.get("validation_status") == "validated" and not result.get("duplicate"):
        from services import telegram      # first-ride announce (no-op unless it's their 1st)
        background_tasks.add_task(telegram.notify_first_ride, store)
        background_tasks.add_task(telegram.check_records)   # new #1 on a visible board?
    return JSONResponse(result, status_code=200 if result.get("duplicate") else 201)
