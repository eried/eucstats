"""Ingest orchestration: attestation -> dedupe -> parse -> summarize -> geo ->
plausibility -> persist (summary + track + raw) -> aggregate."""
from __future__ import annotations

import gzip
import hashlib
import json
import zlib
from datetime import datetime, timedelta

from sqlalchemy.exc import IntegrityError

import config
from ingest.attestation import get_verifier
from ingest.downsample import downsample, encode_track
from ingest.geo import cells_for, country_of
from ingest.parser import parse_csv
from ingest.plausibility import check
from services import settings
from ingest.summary import summarize
from models import Trip, Wheel, utcnow
from repository.riders import RiderRepo
from repository.trips import TripRepo
from services.aggregator import Aggregator
from services.localtime import local_start


class IngestError(Exception):
    def __init__(self, code: int, detail: str):
        super().__init__(detail)
        self.code = code
        self.detail = detail


def _is_gzip(b: bytes) -> bool:
    return len(b) >= 2 and b[0] == 0x1F and b[1] == 0x8B


def _gunzip_capped(raw: bytes, cap: int) -> bytes:
    """Decompress gzip with a hard output cap — defends against gzip bombs."""
    d = zlib.decompressobj(16 + zlib.MAX_WBITS)
    out = d.decompress(raw, cap + 1)
    if d.unconsumed_tail or len(out) > cap:
        raise IngestError(413, "decompressed_too_large")
    out += d.flush()
    if len(out) > cap:
        raise IngestError(413, "decompressed_too_large")
    return out


def _naive(dt):
    return dt.replace(tzinfo=None) if dt is not None else None


def _intval(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _verdict(status: str) -> str:
    """Map internal validation_status to the app-facing verdict."""
    return {"validated": "accepted", "flagged": "under_review",
            "rejected": "rejected"}.get(status, "under_review")


def _parse_iso(s):
    """Parse the app's authoritative ISO-8601 UTC timestamps ('...Z') to naive UTC."""
    if not s or not isinstance(s, str):
        return None
    s = s.strip().replace("Z", "")
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


class IngestService:
    def __init__(self, db):
        self.db = db
        self.trips = TripRepo(db)
        self.riders = RiderRepo(db)
        self.verifier = get_verifier(config.ATTESTATION_MODE, config.ANDROID_PACKAGE)

    def handle(self, meta: dict, raw_bytes: bytes) -> dict:
        res = self.verifier.verify(meta)
        if not res.ok:
            raise IngestError(401, f"attestation_failed:{res.reason}")

        store = meta.get("store_id")
        trip_uuid = meta.get("trip_uuid")
        if not store or not trip_uuid:
            raise IngestError(400, "missing_store_id_or_trip_uuid")
        # Both become keys and are written into logs and admin pages, so they are short strings.
        if not (isinstance(store, str) and isinstance(trip_uuid, str)
                and len(store) <= 128 and len(trip_uuid) <= 128):
            raise IngestError(400, "bad_store_id_or_trip_uuid")
        if settings.is_banned(self.db, store):                       # suspended account: refuse uploads
            raise IngestError(403, "rider_banned")
        allow = settings.ingest_allow(self.db)
        if allow["enabled"] and allow["ids"] and store not in allow["ids"]:
            raise IngestError(403, "rider_not_allowlisted")
        rider = self.riders.get(store)
        if rider is None:
            raise IngestError(400, "rider_not_registered")
        if rider.deleted_at is not None:                             # closed: nothing new is stored
            raise IngestError(403, "account_closed")

        existing = self.trips.get(trip_uuid)
        if existing is not None:
            return {"trip_uuid": trip_uuid,
                    "validation_status": existing.validation_status,
                    "verdict": _verdict(existing.validation_status),
                    "duplicate": True}

        cap = int(config.MAX_DECOMPRESSED_MB * 1024 * 1024)
        try:
            if _is_gzip(raw_bytes):
                data = _gunzip_capped(raw_bytes, cap)
            else:
                if len(raw_bytes) > cap:
                    raise IngestError(413, "payload_too_large")
                data = raw_bytes
            text = data.decode("utf-8", "replace")
        except IngestError:
            raise
        except Exception as e:
            raise IngestError(422, f"decompress_failed:{e}")

        # content integrity: the app sends sha256 of the *uncompressed* CSV
        want_sha = meta.get("file_sha256")
        if want_sha and hashlib.sha256(data).hexdigest() != str(want_sha).strip().lower():
            raise IngestError(422, "checksum_mismatch")

        try:
            tz_off = int(meta.get("tz_offset_min", 0) or 0)
        except (TypeError, ValueError):
            tz_off = 0
        tz_off = max(-840, min(840, tz_off))   # clamp to +-14h (untrusted client value)
        try:
            samples = parse_csv(text, tz_off)
        except Exception as e:
            raise IngestError(422, f"parse_failed:{e}")
        if not samples:
            raise IngestError(422, "no_samples")
        if len(samples) > config.MAX_SAMPLES:
            raise IngestError(413, "too_many_samples")

        cal = settings.get_calibration(self.db)        # admin-tunable physics limits
        thr0 = settings.get_thresholds(self.db)
        sm = summarize(samples, gps_tolerance=thr0["dist_tolerance"], cal=cal,
                       teleport_kmh=thr0["teleport_kmh"])
        # prefer the app's authoritative UTC start/end (the CSV Date is local, no TZ)
        m_start = _parse_iso(meta.get("start_utc")) or _naive(sm.start_utc)
        m_end = _parse_iso(meta.get("end_utc")) or _naive(sm.end_utc)
        # A start further ahead than any time zone is a clock that is wrong, not a slip between
        # local time and UTC, and it would sit on the day/week/month boards and crew ground
        # for as long as the date is ahead. Up to 15 hours ahead is still taken.
        ahead = utcnow() + timedelta(hours=15)
        if (m_start and m_start > ahead) or (m_end and m_end > ahead):
            raise IngestError(422, "trip_in_future")
        is_mock = bool(meta.get("is_mock_location", False))
        thr = thr0                                      # admin-tunable; config defaults (fetched above)
        disabled = settings.pipeline_disabled(self.db)  # admin-switched-off rules
        status, reasons = check(
            samples, sm, is_mock,
            max_kmh=thr["max_kmh"], max_g=thr["max_g"],
            teleport_kmh=thr["teleport_kmh"], teleport_max_jumps=thr["teleport_max_jumps"],
            teleport_gap_s=thr["teleport_gap_s"], teleport_min_kmh=thr["teleport_min_kmh"],
            teleport_min_jump_m=thr["teleport_min_jump_m"], teleport_jump_rate=thr["teleport_jump_rate"],
            dist_tolerance=thr["dist_tolerance"], unverified_dist_km=thr["unverified_dist_km"],
            mismatch_min_km=thr["mismatch_min_km"], disabled=disabled,
        )

        # same rider with a time-overlapping (non-rejected) trip is physically
        # impossible — one person, two wheels at once — and also catches the same
        # ride uploaded from two phones (different trip_uuid, same window).
        if m_start and m_end:
            s0, e0 = m_start, m_end
            clash = (self.db.query(Trip.trip_uuid)
                     .filter(Trip.rider_store_id == store, Trip.trip_uuid != trip_uuid,
                             Trip.validation_status != "rejected",
                             Trip.start_utc.isnot(None), Trip.end_utc.isnot(None),
                             Trip.start_utc < e0, Trip.end_utc > s0)
                     .first())
            if clash and "overlapping_trip" not in reasons and "overlapping_trip" not in disabled:
                reasons.append("overlapping_trip")
        status = "flagged" if reasons else status

        first = next((s for s in samples if s.lat is not None and s.lon is not None), None)
        country = start_lat = start_lon = start_cell = None
        if first:
            start_lat, start_lon = first.lat, first.lon
            country = country_of(start_lat, start_lon)
            cells = cells_for(start_lat, start_lon, config.GRID_ZOOMS)
            start_cell = cells.get(min(config.GRID_ZOOMS)) if cells else None

        wheel = meta.get("wheel") or {}
        wid = self.wheel_key(wheel)
        self._register_wheel(store, wheel, wid, meta.get("app_version"))

        # The crew this ride was done for, decided once, here, and never rewritten. Territory
        # is a record of what was ridden rather than a query over who is in which crew today:
        # if it were the latter, one rider switching crews would redraw months of map, and
        # leaving a crew would erase ground its other members had earned. Costs one indexed
        # lookup per upload, and nothing at all while crews are switched off.
        clan_id = None
        try:
            if settings.crews_enabled(self.db):
                from services.crews import current_clan_id
                clan_id = current_clan_id(self.db, store)
        except Exception:
            clan_id = None

        try:
            trip = self.trips.insert_trip(
                trip_uuid=trip_uuid, rider_store_id=store, wheel_id=wid,
                start_utc=m_start, end_utc=m_end,
                start_local=local_start(m_start, str(meta.get("tz") or tz_off)),
                tz=str(meta.get("tz") or tz_off), tz_known=bool(meta.get("tz_known", True)),
                distance_km=sm.distance_km, duration_s=sm.duration_s, moving_s=sm.moving_s,
                max_speed=sm.max_speed, avg_speed=sm.avg_speed, max_gforce=sm.max_gforce,
                wh_per_km=sm.wh_per_km, max_sustained_w=sm.max_sustained_w,
                max_sustained_a=sm.max_sustained_a, peak_voltage=sm.peak_voltage,
                fastest_0_40_s=sm.fastest_0_40_s,
                max_freespin=sm.max_freespin, max_voltage_sag=sm.max_voltage_sag,
                sustained_accel=sm.sustained_accel,
                ascent_m=sm.ascent_m, descent_m=sm.descent_m, alt_range_m=sm.alt_range_m,
                cutout_count=sm.cutout_count, spin_count=sm.spin_count,
                max_altitude_m=sm.max_altitude_m, min_altitude_m=sm.min_altitude_m,
                max_temp=sm.max_temp, min_temp=sm.min_temp,
                temp_rise_rate=sm.temp_rise_rate, temp_drop_rate=sm.temp_drop_rate,
                max_pwm=sm.max_pwm, min_battery_pct=sm.min_battery_pct,
                g_sust_4s=sm.g_sust_4s, g_sust_6s=sm.g_sust_6s, pwm_sust_3s=sm.pwm_sust_3s,
                speed_sust_5s=sm.speed_sust_5s, speed_sust_10s=sm.speed_sust_10s,
                power_sust_6s=sm.power_sust_6s, current_sust_6s=sm.current_sust_6s,
                g_fast_20=sm.g_fast_20, g_fast_30=sm.g_fast_30, g_fast_40=sm.g_fast_40,
                g_lateral=sm.g_lateral, g_brake=sm.g_brake, shake_index=sm.shake_index,
                accel_g=sm.accel_g, brake_g=sm.brake_g,
                t_0_60_s=sm.t_0_60_s, t_0_100_s=sm.t_0_100_s,
                accel_g_30=sm.accel_g_30, accel_g_50=sm.accel_g_50,
                brake_g_30=sm.brake_g_30, brake_g_50=sm.brake_g_50,
                stop_30_s=sm.stop_30_s, stop_50_s=sm.stop_50_s,
                battery_used_pct=sm.battery_used_pct, est_range_km=sm.est_range_km,
                country=country, start_cell=start_cell, start_lat=start_lat, start_lon=start_lon,
                clan_id=clan_id,
                validation_status=status, flag_reasons=reasons or None,
                schema_version=meta.get("schema_version"), source_app=meta.get("source_app"),
                is_mock_location=is_mock, sample_count=sm.sample_count,
                app_version=meta.get("app_version"),
                os_name=("ios" if meta.get("platform") == "apple" else "android"),
                meta_json=(({k: meta.get(k) for k in ("gps", "os_version", "sample_count")
                             if meta.get(k) is not None}
                            | ({"max_gforce_spike": round(sm.max_gforce_spike, 3)}
                               if (sm.max_gforce_spike and sm.max_gforce
                                   and sm.max_gforce_spike > sm.max_gforce * 1.3) else {})
                            # No serial/MAC -> this trip can't reach any wheel board. Keep what
                            # the app did send so /admin/wheels can tell a phone-only ride (empty)
                            # from a lost-identity upload (brand/name but no key) later.
                            | ({"wheel_unresolved": wheel} if not wid else {}))
                           or None),
            )
        except IntegrityError:
            # a concurrent upload of the same trip_uuid won the insert race -> idempotent duplicate
            self.db.rollback()
            ex = self.trips.get(trip_uuid)
            vs = ex.validation_status if ex else "flagged"
            return {"trip_uuid": trip_uuid, "validation_status": vs,
                    "verdict": _verdict(vs), "duplicate": True}

        track = downsample(samples, config.TRACK_MAX_POINTS)
        if track:
            self.trips.save_track(trip_uuid, encode_track(track))
        self.trips.save_raw(trip_uuid, raw_bytes)

        if status == "validated":
            Aggregator(self.db).apply(trip)
            # The map owes this rider a redraw. Only here: a flagged ride or a rider with no
            # crew changes no squares, and a mark that is set for those means nothing when it
            # is set for a ride that counts. The rebuild itself happens on its own loop, so
            # this costs the upload a boolean -- see territory.mark_dirty and main.py.
            if clan_id:
                try:
                    from services import territory
                    territory.mark_dirty()
                except Exception:
                    pass          # a missed redraw is a stale map, never a failed upload

        return {"trip_uuid": trip_uuid, "validation_status": status,
                "verdict": _verdict(status), "reasons": reasons, "duplicate": False,
                "distance_km": round(sm.distance_km, 3), "country": country}

    @staticmethod
    def _wheel_candidates(wheel: dict) -> list:
        """Every id this upload could identify the wheel by, best first.

        A MAC arrives in two shapes because the app formats it differently depending on which
        code path sent it - "E5:E5:AA:85:6B:4B" from one, "E5E5AA856B4B" from the other - so
        both forms are candidates for the same wheel.
        """
        out = []
        for v in (wheel.get("serial"), wheel.get("ble_mac")):
            v = (v or "").strip()
            if v and v not in out:
                out.append(v)
        mac = (wheel.get("ble_mac") or "").replace(":", "").replace("-", "").upper()
        if mac and mac not in out:
            out.append(mac)
        return out

    def wheel_key(self, wheel: dict):
        """The id to file this ride under: whichever of the wheel's ids we already know.

        Keying on `serial or ble_mac` alone made a wheel into a SECOND wheel the day the app
        started reporting a serial for it, and that happened twice in the library - the same
        InMotion P6 stored once as E5:E5:AA:85:6B:4B and once as A14219B0600259A6, splitting
        one rider's trips across two wheels on every board. Since an upload carries every id
        it knows, an already-known one settles it, and each is remembered against the wheel so
        it works whichever id turns up next time.
        """
        cands = self._wheel_candidates(wheel)
        if not cands:
            return None
        for c in cands:
            if self.db.get(Wheel, c) is not None:
                return c
        known = self.db.query(Wheel).filter(Wheel.alt_keys.isnot(None)).all()
        for w in known:
            try:
                alts = json.loads(w.alt_keys) or []
            except (TypeError, ValueError):
                continue
            if any(c in alts for c in cands):
                return w.wheel_id
        return cands[0]

    def _register_wheel(self, store, wheel: dict, wid, app_version=None):
        if not wid:
            return
        w = self.db.get(Wheel, wid)
        if w is None:
            import services.settings as settings   # canonicalize a mislabeled brand/model on the way in
            brand, model = settings.canonicalize_name(
                wheel.get("brand"), wheel.get("model"), app_version, settings.get_name_rules(self.db))
            w = Wheel(wheel_id=wid, rider_store_id=store, brand=brand, model=model,
                      ble_name=wheel.get("ble_name"), firmware=wheel.get("firmware"),
                      ble_mac=wheel.get("ble_mac"), serial=wheel.get("serial"))
            self.db.add(w)
        else:
            w.last_seen = utcnow()
            # Firmware and BLE name change over the life of a wheel - riders flash new
            # firmware and rename wheels - and writing them only on first sight froze them at
            # whatever the wheel shipped with. MackNificent's Panther still read GW2026201
            # here weeks after he had flashed GW2026202, which is worse than showing nothing:
            # it reads as a fact. An upload that simply omits a field is not a correction, so
            # a missing value never erases what we already knew. The same holds for the
            # serial and the MAC: an upload from a session that only managed to read one of
            # them must not blank the other.
            for field in ("firmware", "ble_name", "ble_mac", "serial"):
                fresh = (wheel.get(field) or "").strip()
                if fresh and fresh != getattr(w, field):
                    setattr(w, field, fresh)
        if w is not None:                          # remember every id this wheel answers to
            try:
                alts = set(json.loads(w.alt_keys) or [])
            except (TypeError, ValueError):
                alts = set()
            fresh = alts | set(self._wheel_candidates(wheel))
            if fresh != alts:
                w.alt_keys = json.dumps(sorted(fresh))
        self.db.commit()
