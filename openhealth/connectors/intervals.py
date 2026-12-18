"""Intervals.icu connector using personal API keys (aggregates Wahoo, Polar, Suunto, Zwift, Oura, WHOOP, etc.)."""

import gzip
import io
import json
import re
from collections import defaultdict
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import requests

from .. import ingest, store
from ..model import DAILY, Problem, text, today, valid_day
from .base import Connector, seal, unseal

BASE = "https://intervals.icu/api/v1"


def request(method, path, *, auth=None, params=None, binary=False):
    hdrs = {"Accept": "*/*" if binary else "application/json"}
    try:
        with requests.request(
            method, BASE + path, auth=auth, headers=hdrs, params=params, timeout=(8, 35), allow_redirects=False, stream=True
        ) as resp:
            if resp.status_code == 204:
                return b"" if binary else None
            if resp.status_code == 404 and binary:
                return b""
            if resp.status_code not in (200, 201):
                hint = {
                    401: " Check your Intervals.icu API key.",
                    403: " Check your Athlete ID and API key permissions.",
                    429: " Rate limit reached. Try again later.",
                }
                raise Problem(f"Intervals.icu {path} returned HTTP {resp.status_code}.{hint.get(resp.status_code, '')}", 502)
            data = bytearray()
            for chunk in resp.iter_content(65536):
                data.extend(chunk)
                if len(data) > 64 * 1024**2:
                    raise Problem("Intervals.icu reply too large. Request a shorter period.", 502)
            if binary:
                return bytes(data)
            return resp.json() if not data else json.loads(bytes(data).decode("utf-8"))
    except Problem:
        raise
    except (requests.RequestException, ValueError) as exc:
        raise Problem(f"Cannot read Intervals.icu {path}. Check connectivity and credentials.", 502) from exc


def num(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        v = float(value)
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def put_daily(target, key, value):
    v = num(value)
    if v is None:
        return
    low, high = DAILY[key]
    if low <= v <= high:
        target[key] = round(v, 2) if not v.is_integer() else int(v)


def normalize_wellness(rows, days):
    if not isinstance(rows, list):
        return 0
    count = 0
    for row in rows:
        if not isinstance(row, dict) or not row.get("id"):
            continue
        try:
            day = valid_day(str(row["id"])[:10])
        except Problem:
            continue
        m = {}
        put_daily(m, "weight", row.get("weight"))
        put_daily(m, "rhr", row.get("restingHR"))
        put_daily(m, "hrv", row.get("hrv") if row.get("hrv") is not None else row.get("hrvSDNN"))
        sleep = num(row.get("sleepSecs"))
        if sleep is not None and sleep > 0:
            put_daily(m, "sleep", round(sleep / 60, 1))
        put_daily(m, "sleep_score", row.get("sleepScore"))
        put_daily(m, "steps", row.get("steps"))
        put_daily(m, "spo2", row.get("spO2"))
        put_daily(m, "respiration", row.get("respiration"))
        put_daily(m, "vo2", row.get("vo2max"))
        readiness = num(row.get("readiness"))
        if readiness is not None and 0 <= readiness <= 100:
            put_daily(m, "recovery", readiness)
        if m:
            days[day].update(m)
            count += 1
    return count


def normalize_activities(rows, activities):
    if not isinstance(rows, list):
        return 0
    count = 0
    for row in rows:
        if not isinstance(row, dict) or row.get("deleted"):
            continue
        start_local = str(row.get("start_date_local") or "")
        if len(start_local) < 10:
            continue
        try:
            day = valid_day(start_local[:10])
        except Problem:
            continue
        seconds = num(row.get("moving_time")) or num(row.get("elapsed_time"))
        sport = row.get("type")
        if not sport or not seconds or seconds <= 0:
            continue
        aid = str(row.get("id")) if row.get("id") is not None else None
        a = {"sport": str(sport), "duration": round(seconds / 60, 4)}
        if len(start_local) >= 19 and start_local[10] in ("T", " "):
            a["time"] = start_local[11:19]
        if isinstance(row.get("name"), str) and row["name"].strip():
            a["title"] = row["name"].strip()[:200]
        if dist := num(row.get("distance")):
            if dist > 0:
                a["distance"] = round(dist / 1000, 4)
        if elapsed := num(row.get("elapsed_time")):
            if elapsed > 0:
                a["elapsed_seconds"] = round(elapsed, 2)
        for src, dst in (
            ("average_heartrate", "avg_hr"),
            ("max_heartrate", "max_hr"),
            ("total_elevation_gain", "elevation"),
            ("calories", "kcal"),
            ("icu_training_load", "load"),
            ("icu_weighted_avg_watts", "weighted_power"),
        ):
            v = num(row.get(src))
            if v is not None and v > 0:
                a[dst] = round(v, 2)
        power = num(row.get("icu_average_watts")) or num(row.get("average_watts"))
        if power is not None and power > 0:
            a["power"] = round(power, 2)
        cad = num(row.get("average_cadence"))
        if cad is not None and cad > 0:
            if "run" in str(sport).lower() and cad < 120:
                cad *= 2
            a["cadence"] = round(cad, 1)
        rpe = num(row.get("perceived_exertion")) or num(row.get("icu_rpe"))
        if rpe is not None and 1 <= rpe <= 10:
            a["effort"] = round(rpe, 1)
        if row.get("trainer") and "run" in str(sport).lower():
            a["run_type"] = "treadmill"
        if aid:
            a["provider_id"] = f"intervals:{aid}"
        activities.append((day, a, aid))
        count += 1
    return count


class IntervalsConnector(Connector):
    id = "intervals"
    name = "Intervals.icu"
    source = "Intervals.icu"
    auth_type = "api_key"
    description = "Pull wellness and workouts synced from Wahoo, Polar, Suunto, Zwift, Hammerhead, Oura, WHOOP and more via your Intervals.icu API key."
    capabilities = {
        "daily": True,
        "sleep": True,
        "activities": True,
        "fit_download": True,
        "activity_detail": True,
        "history_backfill": True,
        "extra_tools": False,
        "sleep_samples": False,
    }

    def _auth(self, db, key):
        return unseal(
            db,
            key,
            self.auth_key,
            "Connect Intervals.icu before syncing.",
            "Cannot unlock Intervals.icu credentials. Reconnect with your API key.",
        )

    def connect(self, db, key, data):
        api_key = text(data.get("api_key"), "Intervals.icu API key", 4096)
        if not api_key.isascii() or not all(33 <= ord(c) < 127 for c in api_key):
            raise Problem("API keys cannot contain whitespace or control characters.")
        athlete_id = str(data.get("athlete_id") or "0").strip() or "0"
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", athlete_id):
            raise Problem("Enter a valid Intervals.icu Athlete ID (for example i12345) or leave blank.")
        profile = request("GET", f"/athlete/{athlete_id}", auth=("API_KEY", api_key))
        if not isinstance(profile, dict) or not profile.get("id"):
            raise Problem("Intervals.icu did not return an athlete profile. Check your API key.", 502)
        resolved = str(profile["id"])
        seal(db, key, self.auth_key, {"api_key": api_key, "athlete_id": resolved})
        store.put(db, self.config_key, {"athlete_id": resolved, "name": str(profile.get("name") or "")[:80]})

    def disconnect(self, db, key, online=True):
        db.execute("DELETE FROM settings WHERE key LIKE 'conn:intervals:%'")
        return True

    def poll(self, db, key, start, end):
        first, last = date.fromisoformat(valid_day(start)), date.fromisoformat(valid_day(end))
        profile = store.get(db, "profile")
        current = date.fromisoformat(today(profile))
        if not 0 <= (last - first).days < 31 or last > current:
            raise Problem("Choose up to 31 days ending no later than today.")
        auth = self._auth(db, key)
        creds = ("API_KEY", auth["api_key"])
        athlete = auth["athlete_id"]
        with store.tracked(db, self.source) as run:
            run.notes.append(f"{start} to {end}.")
            days, activities, raw = defaultdict(dict), [], []
            params = {"oldest": start, "newest": end}
            aborted = False
            for label, path, handler in (
                ("wellness", f"/athlete/{athlete}/wellness", lambda d: normalize_wellness(d, days)),
                ("activities", f"/athlete/{athlete}/activities", lambda d: normalize_activities(d, activities)),
            ):
                try:
                    data = request("GET", path, auth=creds, params=params)
                except Problem as exc:
                    run.warn(f"{label}: {exc}")
                    if "HTTP 429" in str(exc) or "HTTP 401" in str(exc):
                        aborted = True
                        break
                    continue
                if data is not None:
                    raw.append({"endpoint": path, "params": params, "result": data})
                    handler(data)
            if not raw and aborted:
                raise Problem(" ".join(run.notes) or "No Intervals.icu reply.", 502)
            if raw:
                run.file = store.archive(db, f"intervals-{start}-{end}.json", io.BytesIO(store.encoded(raw).encode()), "Intervals.icu")
            for day, data, uid in [(k, v, None) for k, v in days.items()] + activities:
                if not start <= day <= end:
                    continue
                try:
                    run.add("activity" if "sport" in data else "daily", day, self.source, data, uid)
                except Problem as exc:
                    run.warn(f"{day}: {exc}")
            if not sum(run.counts.values()):
                run.warn("No measurements imported for this period.")
        return run.id

    def activity_detail(self, db, key, a, refresh=False):
        return {
            "available": True,
            "provider": "Intervals.icu",
            "can_fit": True,
            "fit_note": "Downloads the original FIT file from Intervals.icu when available.",
            "summary": [],
            "info": [],
            "laps": [],
            "fetched": datetime.now(UTC).isoformat(timespec="seconds"),
            "errors": [],
        }

    def activity_fit(self, db, key, a):
        auth = self._auth(db, key)
        aid = str(a["external"])
        zone = ZoneInfo(store.get(db, "profile")["timezone"])
        label = f"Intervals.icu FIT {a['day']} {a['sport']}"[:100]
        with store.tracked(db, label) as run:
            raw = request("GET", f"/activity/{aid}/file", auth=("API_KEY", auth["api_key"]), binary=True)
            if not raw:
                raise Problem("Intervals.icu does not have an original FIT file for this activity.", 404)
            is_gz = raw[:2] == b"\x1f\x8b"
            run.file = store.archive(
                db, f"intervals-{aid}.{'fit.gz' if is_gz else 'fit'}", io.BytesIO(raw), "Intervals.icu"
            )
            fit_bytes = gzip.decompress(raw) if is_gz else raw
            try:
                ingest.read_fit(run, io.BytesIO(fit_bytes), zone, provider=(self.id, self.source, aid))
            except (*ingest.BAD_FORMAT, Problem) as exc:
                run.warn(f"Could not decode FIT file: {exc}")
        return run.file
