"""Garmin Connect connector using Garmin's official Personal API (no partner application or password)."""

import base64
import io
import json
import time
import zipfile
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

from .. import ingest, insights, store
from ..model import DAILY, Problem, text, today, valid_day
from .base import Connector, seal, unseal

BASE = "https://personal.connectapi.garmin.com"
TOKEN_PATH = "/personalapitoken-service/personal-api/personal-api-key/token"
BEST_SPLIT_MAP = {
    "fastestSplit_1000": "1000",
    "fastestSplit_1609": "1609.344",
    "fastestSplit_5000": "5000",
    "fastestSplit_10000": "10000",
    "fastestSplit_21098": "21097.5",
    "fastestSplit_42195": "42195",
}


def request(method, path, *, headers=None, params=None, binary=False):
    hdrs = {"Accept": "*/*" if binary else "application/json", **(headers or {})}
    try:
        with requests.request(
            method, BASE + path, headers=hdrs, params=params, timeout=(8, 35), allow_redirects=False, stream=True
        ) as resp:
            if resp.status_code == 204:
                return b"" if binary else None
            if resp.status_code not in (200, 201):
                detail = ""
                if resp.status_code == 429:
                    try:
                        retry = resp.json().get("retryInSeconds")
                        if retry:
                            detail = f" Retry in {retry}s."
                    except ValueError:
                        pass
                hint = {
                    401: " Check or replace your Garmin Personal API key.",
                    403: " Check your Garmin Personal API key permissions.",
                    429: f" Rate limit reached.{detail} Try again later.",
                }
                raise Problem(f"Garmin {path} returned HTTP {resp.status_code}.{hint.get(resp.status_code, '')}", 502)
            data = bytearray()
            for chunk in resp.iter_content(65536):
                data.extend(chunk)
                if len(data) > 64 * 1024**2:
                    raise Problem("Garmin reply too large. Request a shorter period.", 502)
            if binary:
                return bytes(data)
            raw_text = bytes(data).decode("utf-8", errors="replace").strip()
            if not raw_text:
                return None
            if path == TOKEN_PATH:
                if raw_text.startswith("{"):
                    obj = json.loads(raw_text)
                    token = obj.get("token") or obj.get("access_token")
                    if token:
                        return str(token)
                return raw_text.strip('"')
            return json.loads(raw_text)
    except Problem:
        raise
    except (requests.RequestException, ValueError) as exc:
        raise Problem(f"Cannot read Garmin {path}. Check connectivity and your API key.", 502) from exc


def jwt_expiry(token):
    try:
        parts = token.split(".")
        if len(parts) < 2:
            return time.time() + 23 * 3600
        padded = parts[1] + "=" * (-len(parts[1]) % 4)
        claims = json.loads(base64.urlsafe_b64decode(padded))
        exp = claims.get("exp")
        if isinstance(exp, (int, float)) and exp > time.time():
            return float(exp)
    except (ValueError, TypeError):
        pass
    return time.time() + 23 * 3600


def exchange_token(api_key):
    token = request("POST", TOKEN_PATH, headers={"Authorization": f"ApiKey {api_key}", "Accept": "*/*"})
    if not isinstance(token, str) or len(token) < 16:
        raise Problem("Garmin did not return a valid access token. Check your Personal API key.", 502)
    return token, jwt_expiry(token)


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


def extract_day(value):
    if isinstance(value, dict):
        value = value.get("localDate") or value.get("date") or ""
    if isinstance(value, str) and len(value) >= 10:
        try:
            return valid_day(value[:10])
        except Problem:
            return None
    return None


def normalize_summaries(payload, days):
    rows = payload.get("data", []) if isinstance(payload, dict) else (payload if isinstance(payload, list) else [])
    count = 0
    for row in rows:
        if not isinstance(row, dict):
            continue
        day = extract_day(row.get("calendarDate") or row.get("date"))
        if not day:
            continue
        m = {}
        put_daily(m, "steps", row.get("totalSteps"))
        put_daily(m, "rhr", row.get("restingHeartRate"))
        put_daily(m, "hr", row.get("averageHeartRate") or row.get("minAvgHeartRate"))
        put_daily(m, "kcal", row.get("activeKilocalories"))
        dist = num(row.get("totalDistanceMeters"))
        if dist is not None and dist >= 0:
            put_daily(m, "distance", round(dist / 1000, 3))
        mod = num(row.get("moderateIntensityMinutes")) or 0
        vig = num(row.get("vigorousIntensityMinutes")) or 0
        if mod + vig > 0:
            put_daily(m, "exercise", mod + vig)
        stress = num(row.get("averageStressLevel"))
        if stress is not None and stress > 0:
            put_daily(m, "stress", stress)
        put_daily(m, "spo2", row.get("averageSpo2") or row.get("averageSpO2"))
        put_daily(m, "respiration", row.get("avgWakingRespirationValue"))
        padding = m.keys() <= {"steps", "kcal", "distance", "exercise"} and not any(m.values())
        if m and not padding:
            days[day].update(m)
            count += 1
    return count


def normalize_sleep(payload, days):
    if isinstance(payload, dict):
        rows = payload.get("data") or payload.get("dailySleepDTOs") or ([payload] if payload.get("calendarDate") else [])
    elif isinstance(payload, list):
        rows = payload
    else:
        rows = []
    count = 0
    for item in rows:
        if not isinstance(item, dict):
            continue
        row = item.get("dailySleepDTO") if isinstance(item.get("dailySleepDTO"), dict) else item
        day = extract_day(row.get("calendarDate") or item.get("calendarDate"))
        if not day:
            continue
        m = {}
        for src, key in (
            ("sleepTimeSeconds", "sleep"),
            ("deepSleepSeconds", "deep"),
            ("lightSleepSeconds", "light"),
            ("remSleepSeconds", "rem"),
            ("awakeSleepSeconds", "awake"),
        ):
            sec = num(row.get(src))
            if sec is not None and sec >= 0:
                put_daily(m, key, round(sec / 60, 1))
        scores = row.get("sleepScores")
        score = None
        if isinstance(scores, dict):
            overall = scores.get("overall")
            score = overall.get("value") if isinstance(overall, dict) else overall
        score = score if score is not None else row.get("sleepScore")
        put_daily(m, "sleep_score", score)
        put_daily(m, "respiration", row.get("averageRespirationValue"))
        put_daily(m, "spo2", row.get("averageSpO2Value"))
        put_daily(m, "sleep_hr_min", row.get("lowestHeartRate") or row.get("minHeartRate"))
        if "rhr" not in days[day]:
            put_daily(m, "rhr", item.get("restingHeartRate") or row.get("restingHeartRate"))
        if m and m.get("sleep", 1) > 0:
            days[day].update(m)
            count += 1
    return count


def normalize_hrv(payload, days):
    if isinstance(payload, dict):
        rows = payload.get("hrvSummaries") or payload.get("data") or ([payload["hrvSummary"]] if isinstance(payload.get("hrvSummary"), dict) else [])
    elif isinstance(payload, list):
        rows = payload
    else:
        rows = []
    count = 0
    for row in rows:
        if not isinstance(row, dict):
            continue
        day = extract_day(row.get("calendarDate") or row.get("date"))
        if not day:
            continue
        val = row.get("lastNightAvg") or row.get("weeklyAvg")
        m = {}
        put_daily(m, "hrv", val)
        if m:
            days[day].update(m)
            count += 1
    return count


def normalize_weight(payload, days):
    if isinstance(payload, dict):
        rows = payload.get("dailyWeightSummaries") or payload.get("dateWeightList") or payload.get("data") or []
    elif isinstance(payload, list):
        rows = payload
    else:
        rows = []
    count = 0
    for row in rows:
        if not isinstance(row, dict):
            continue
        day = extract_day(row.get("summaryDate") or row.get("calendarDate") or row.get("date"))
        if not day:
            continue
        raw = num(row.get("weight"))
        if raw is None and isinstance(row.get("latestWeight"), dict):
            raw = num(row["latestWeight"].get("weight"))
        if raw is None or raw <= 0:
            continue
        # Garmin Personal API returns weight in grams despite the OpenAPI spec claiming kg.
        kg = round(raw / 1000, 2) if raw > 1000 else round(raw, 2)
        m = {}
        put_daily(m, "weight", kg)
        if m:
            days[day].update(m)
            count += 1
    return count


def sport_name(raw):
    if isinstance(raw, dict):
        raw = raw.get("typeKey") or raw.get("typeName") or ""
    key = str(raw or "Workout").strip().lower()
    friendly = {
        "running": "Running",
        "street_running": "Running",
        "track_running": "Track Running",
        "trail_running": "Trail Running",
        "treadmill_running": "Treadmill Running",
        "cycling": "Cycling",
        "road_biking": "Cycling",
        "mountain_biking": "Mountain Biking",
        "indoor_cycling": "Indoor Cycling",
        "virtual_ride": "Virtual Ride",
        "walking": "Walking",
        "hiking": "Hiking",
        "lap_swimming": "Swimming",
        "open_water_swimming": "Open Water Swimming",
        "strength_training": "Strength",
    }
    return friendly.get(key, key.replace("_", " ").title() or "Workout")


def normalize_activities(payload, days, activities):
    rows = payload if isinstance(payload, list) else (payload.get("activities") or payload.get("data") or [] if isinstance(payload, dict) else [])
    count = 0
    for row in rows:
        if not isinstance(row, dict):
            continue
        start_local = str(row.get("startTimeLocal") or "")
        day = extract_day(start_local)
        if not day:
            continue
        moving = num(row.get("movingDuration")) or num(row.get("duration"))
        if not moving or moving <= 0:
            continue
        sport = sport_name(row.get("activityType"))
        aid = str(row.get("activityId")) if row.get("activityId") is not None else None
        a = {"sport": sport, "duration": round(moving / 60, 4)}
        if len(start_local) >= 19 and start_local[10] in (" ", "T"):
            a["time"] = start_local[11:19]
        if isinstance(row.get("activityName"), str) and row["activityName"].strip():
            a["title"] = row["activityName"].strip()[:200]
        if dist := num(row.get("distance")):
            if dist > 0:
                a["distance"] = round(dist / 1000, 4)
        if elapsed := num(row.get("elapsedDuration")):
            if elapsed > 0:
                a["elapsed_seconds"] = round(elapsed, 2)
        for src, dst in (
            ("averageHR", "avg_hr"),
            ("maxHR", "max_hr"),
            ("elevationGain", "elevation"),
            ("calories", "kcal"),
            ("avgPower", "power"),
            ("normPower", "weighted_power"),
            ("activityTrainingLoad", "load"),
        ):
            v = num(row.get(src))
            if v is not None and v > 0:
                a[dst] = round(v, 2)
        cad = num(row.get("averageRunningCadenceInStepsPerMinute")) or num(row.get("averageBikingCadenceInRevPerMinute"))
        if cad is not None and cad > 0:
            a["cadence"] = round(cad, 1)
        if "trail" in sport.lower():
            a["run_type"] = "trail"
        elif "treadmill" in sport.lower():
            a["run_type"] = "treadmill"
        efforts = {}
        for src, meters in BEST_SPLIT_MAP.items():
            sec = num(row.get(src))
            if sec is not None and sec > 0:
                efforts[meters] = round(sec, 2)
        if efforts:
            a["best_efforts"] = efforts
        stats = {}
        for src, dst, scale in (
            ("averageSpeed", "avg_speed", 1),
            ("maxSpeed", "max_speed", 1),
            ("elevationLoss", "descent", 1),
            ("maxPower", "max_power", 1),
            ("normPower", "normalized_power", 1),
            ("trainingStressScore", "tss", 1),
            ("aerobicTrainingEffect", "aerobic_te", 1),
            ("anaerobicTrainingEffect", "anaerobic_te", 1),
            ("avgVerticalOscillation", "vertical_oscillation", 10),  # cm → mm
            ("avgGroundContactTime", "ground_contact", 1),
            ("avgStrideLength", "step_length", 10),  # cm → mm
            ("avgVerticalRatio", "vertical_ratio", 1),
            ("avgGroundContactBalance", "balance", 1),  # % of ground time on the left foot
        ):
            v = num(row.get(src))
            if v is not None and v > 0:
                stats[dst] = round(v * scale, 2)
        if stats:
            a["stats"] = stats
        if aid:
            a["provider_id"] = f"garmin:{aid}"
        vo2 = num(row.get("vO2MaxValue"))
        if vo2 is not None and vo2 > 0:
            put_daily(days[day], "vo2", vo2)
        activities.append((day, a, aid))
        count += 1
    return count


class GarminConnector(Connector):
    id = "garmin"
    name = "Garmin Connect"
    source = "Garmin"
    auth_type = "api_key"
    description = "Sync daily summaries, sleep, HRV, weight, workouts and original FIT files via Garmin's official Personal API."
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
            "Connect Garmin Connect before syncing.",
            "Cannot unlock Garmin authorization. Reconnect with your Personal API key.",
        )

    def _token(self, db, key, force=False):
        auth = self._auth(db, key)
        if not force and auth.get("access") and auth.get("expires", 0) > time.time() + 120:
            return auth["access"]
        access, expires = exchange_token(auth["api_key"])
        auth = {**auth, "access": access, "expires": expires}
        seal(db, key, self.auth_key, auth)
        db.commit()
        return access

    def _get(self, db, key, path, *, params=None, binary=False):
        token = self._token(db, key)
        try:
            return request("GET", path, headers={"Authorization": f"Bearer {token}"}, params=params, binary=binary)
        except Problem as exc:
            if "HTTP 401" not in str(exc):
                raise
            token = self._token(db, key, force=True)
            return request("GET", path, headers={"Authorization": f"Bearer {token}"}, params=params, binary=binary)

    def connect(self, db, key, data):
        api_key = text(data.get("api_key"), "Garmin Personal API key", 4096)
        if not api_key.isascii() or not all(33 <= ord(c) < 127 for c in api_key):
            raise Problem("API keys cannot contain whitespace or control characters.")
        access, expires = exchange_token(api_key)
        cfg = {}
        try:
            settings = request("GET", "/userprofile-service/userprofile/settings", headers={"Authorization": f"Bearer {access}"})
            if isinstance(settings, dict) and settings.get("timeZone"):
                cfg["timezone"] = str(settings["timeZone"])
        except Problem as exc:
            if "HTTP 401" in str(exc) or "HTTP 403" in str(exc):
                raise
        seal(db, key, self.auth_key, {"api_key": api_key, "access": access, "expires": expires})
        store.put(db, self.config_key, cfg)

    def disconnect(self, db, key, online=True):
        db.execute("DELETE FROM settings WHERE key LIKE 'conn:garmin:%'")
        return True

    def poll(self, db, key, start, end):
        first, last = date.fromisoformat(valid_day(start)), date.fromisoformat(valid_day(end))
        profile = store.get(db, "profile")
        current = date.fromisoformat(today(profile))
        if not 0 <= (last - first).days < 31 or last > current:
            raise Problem("Choose up to 31 days ending no later than today.")
        with store.tracked(db, self.source) as run:
            run.notes.append(f"{start} to {end}.")
            days, activities, raw = defaultdict(dict), [], []
            endpoints = [
                ("dailysummaries", "/usersummary-service/v2/dailysummaries", {"startDate": start, "endDate": end}, normalize_summaries),
                ("sleep", "/sleep-service/sleep/dailySleepSummariesByDate", {"startDate": start, "endDate": end}, normalize_sleep),
                ("hrv", f"/hrv-service/hrv/daily/{start}/{end}", None, normalize_hrv),
                ("weight", f"/weight-service/weight/range/{start}/{end}", None, normalize_weight),
            ]
            aborted = False
            for label, path, params, parser in endpoints:
                try:
                    data = self._get(db, key, path, params=params)
                except Problem as exc:
                    run.warn(f"{label}: {exc}")
                    if "HTTP 429" in str(exc) or "HTTP 401" in str(exc):
                        aborted = True
                        break
                    continue
                if data is not None:
                    raw.append({"endpoint": path, "params": params, "result": data})
                    parser(data, days)
            if not aborted:
                for page in range(10):
                    params = {"startDate": start, "endDate": end, "start": page * 100, "limit": 100}
                    try:
                        data = self._get(db, key, "/activitylist-service/activities/search/activities", params=params)
                    except Problem as exc:
                        run.warn(f"activities: {exc}")
                        break
                    if not data:
                        break
                    raw.append({"endpoint": "/activitylist-service/activities/search/activities", "params": params, "result": data})
                    count = normalize_activities(data, days, activities)
                    if count < 100:
                        break
            if not raw and aborted:
                raise Problem(" ".join(run.notes) or "No Garmin reply.", 502)
            if raw:
                run.file = store.archive(db, f"garmin-{start}-{end}.json", io.BytesIO(store.encoded(raw).encode()), "Garmin")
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

    def cached_detail(self, db, a):
        cached = store.get(db, f"conn:garmin:activity:{a['external']}")
        if not cached:
            return None
        return {
            "available": True,
            "provider": "Garmin",
            "can_fit": True,
            "fit_note": "Downloaded directly from Garmin Connect. Stays on this device.",
            **cached,
        }

    def activity_detail(self, db, key, a, refresh=False):
        aid = str(a["external"])
        cache = f"conn:garmin:activity:{aid}"
        cached = store.get(db, cache)
        if cached and not refresh:
            return self.cached_detail(db, a)
        data = self._get(db, key, f"/activity-service/activity/{aid}")
        if not isinstance(data, dict):
            raise Problem("Garmin no longer lists this activity.", 404)
        summary_dto = data.get("summaryDTO") or {}
        summary = []
        for label, field, suffix in (
            ("Average speed", "averageSpeed", " m/s"),
            ("Training load", "activityTrainingLoad", ""),
            ("Aerobic TE", "trainingEffect", ""),
            ("Anaerobic TE", "anaerobicTrainingEffect", ""),
            ("Average respiration", "averageRespirationRate", " br/min"),
            ("Average temperature", "averageTemperature", " °C"),
        ):
            v = num(summary_dto.get(field))
            if v is not None and v > 0:
                summary.append([label, f"{round(v, 2):g}{suffix}"])
        info = []
        if data.get("locationName"):
            info.append(["Location", str(data["locationName"])])
        if summary_dto.get("directWorkoutFeel") is not None:
            info.append(["Feel", str(summary_dto["directWorkoutFeel"])])
        if summary_dto.get("directWorkoutRpe") is not None:
            info.append(["RPE", str(summary_dto["directWorkoutRpe"])])
        out = {
            "label": aid,
            "location": data.get("locationName"),
            "summary": summary,
            "info": info,
            "laps": [],
            "fetched": datetime.now(UTC).isoformat(timespec="seconds"),
            "errors": [],
        }
        store.put(db, cache, out)
        db.commit()
        return self.cached_detail(db, a)

    def activity_fit(self, db, key, a):
        aid = str(a["external"])
        zone = ZoneInfo(store.get(db, "profile")["timezone"])
        label = f"Garmin FIT {a['day']} {a['sport']}"[:100]
        with store.tracked(db, label) as run:
            raw = self._get(db, key, f"/download-service/files/activity/{aid}", binary=True)
            if not raw:
                raise Problem("Garmin returned no activity file for this session.", 404)
            is_zip = raw[:2] == b"PK"
            run.file = store.archive(
                db, f"garmin-{aid}.{'zip' if is_zip else 'fit'}", io.BytesIO(raw), "Garmin"
            )
            fit_bytes = None
            if is_zip:
                with zipfile.ZipFile(io.BytesIO(raw)) as z:
                    member = next((m for m in z.infolist() if not m.is_dir() and Path(m.filename).suffix.lower() == ".fit"), None)
                    if member:
                        fit_bytes = z.read(member)
            else:
                fit_bytes = raw
            if not fit_bytes:
                run.warn("No FIT file found inside Garmin download archive.")
            else:
                try:
                    ingest.read_fit(run, io.BytesIO(fit_bytes), zone, provider=(self.id, self.source, aid))
                except (*ingest.BAD_FORMAT, Problem) as exc:
                    run.warn(f"Could not decode FIT file: {exc}")
        return run.file

    def fetch_missing_files(self, db, key, start, end):
        since = (datetime.now(UTC) - timedelta(days=1)).isoformat(timespec="seconds")
        recent = db.execute("SELECT count(*) FROM runs WHERE source LIKE 'Garmin FIT %' AND started>=?", (since,)).fetchone()[0]
        if recent >= 10:
            return
        summaries, files = defaultdict(list), defaultdict(list)
        for row in db.execute("SELECT * FROM entries WHERE kind='activity' AND day BETWEEN ? AND ?", (start, end)):
            a = store.item(row, private=True)
            if a["source"] == self.source and insights.sport_key(a["sport"]) in ("run", "ride"):
                summaries[a["day"]].append(a)
            elif a.get("gap_mps") or a.get("power20") or a["source"] == "FIT":
                files[a["day"]].append(a)
        for day in sorted(summaries, reverse=True):
            for a in summaries[day]:
                if any(insights.same_session(a, b) for b in files[day]):
                    continue
                try:
                    self.activity_fit(db, key, a)
                except Problem:
                    return
                recent += 1
                if recent >= 10:
                    return
