"""Import user-owned exports. Keep the original even when a field has no dashboard tile."""

import csv
import gzip
import hashlib
import math
import io
import json
import re
import struct
import zipfile
import zlib
from array import array
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from statistics import fmean
from zoneinfo import ZoneInfo

import fitdecode
from defusedxml import ElementTree as XML
from defusedxml.common import DefusedXmlException

from . import overnight, running, store
from .model import ACTIVITY, DAILY, RUN_FIELDS, Problem, left_share, number, text, valid_day

FORMATS = {".csv", ".json", ".fit", ".tcx", ".gpx", ".xml"}
MAX_UNPACKED = 2 * 1024**3
MAX_MEMBER = 64 * 1024**2
BAD_FORMAT = (ValueError, TypeError, OverflowError, EOFError, KeyError, IndexError, struct.error, StopIteration,
              gzip.BadGzipFile, zlib.error,
              fitdecode.FitError, XML.ParseError, DefusedXmlException, zipfile.BadZipFile, csv.Error)


def import_file(db, name, stream, csv_units=None):
    profile = store.get(db, "profile")
    zone = ZoneInfo(profile["timezone"])
    csv_units = csv_units or profile["units"]
    if csv_units not in ("metric", "us"):
        raise Problem("Choose miles or kilometers for display-unit CSV exports.")
    with store.tracked(db, f"Import: {Path(name).name[:95]}") as run:
        try:
            run.file = store.archive(db, name, stream, "Import")
            ext = Path(name).suffix.lower()
            if ext == ".zip":
                with zipfile.ZipFile(stream) as z:
                    members = [f for f in z.infolist() if not f.is_dir() and not f.filename.startswith("__MACOSX/")]
                    if len(members) > 15000 or sum(f.file_size for f in members) > MAX_UNPACKED:
                        raise Problem("Archive exceeds 15,000 files or 2 GiB expanded. Split it into smaller batches.")
                    if "openhealth.json" in z.namelist():
                        raise Problem("This is an OpenHealth backup. Use the restore command on an empty vault.")
                    apple = any(Path(f.filename).name.lower() == "export.xml" for f in members)
                    index = next((f for f in members if Path(f.filename).name.lower() == "activities.csv"), None)
                    garmin = any("di-connect" in f.filename.lower() and "uploaded-files" in f.filename.lower() for f in members)
                    by_file = {}
                    if index and not apple:
                        if index.file_size > MAX_MEMBER:
                            raise Problem("Activities index exceeds 64 MiB.")
                        with z.open(index) as f:
                            by_file = index_activities(run, f, zone, {Path(i.filename).name for i in members}, csv_units)
                    skipped = 0
                    remaining = MAX_UNPACKED
                    for f in members:
                        suffix = Path(f.filename).suffix.lower()
                        name = Path(f.filename).name
                        if f is index and not apple:
                            continue
                        if (apple and name.lower() != "export.xml" or garmin and "uploaded-files" not in f.filename.lower()
                                or index and suffix not in (".fit", ".tcx", ".gpx", ".gz")
                                or suffix not in FORMATS | {".gz"}):
                            skipped += 1
                            continue
                        if f.flag_bits & 1:
                            raise Problem("Unzip encrypted files locally before importing.")
                        with z.open(f) as inp:
                            if suffix == ".gz":
                                remaining -= parse_gzip(run, name, inp, zone, by_file.get(name), remaining)
                            else:
                                remaining -= f.file_size
                                if remaining < 0:
                                    raise Problem("Expanded activity archive exceeds 2 GiB.")
                                parse(run, suffix, inp, zone, f.file_size, by_file.get(name), csv_units, name)
                    if skipped:
                        run.notes.append(f"{skipped} companion files kept in the original ZIP only.")
            elif ext == ".gz":
                parse_gzip(run, name, stream, zone, None, MAX_MEMBER)
            else:
                size = stream.seek(0, 2)
                stream.seek(0)
                parse(run, ext, stream, zone, size, csv_units=csv_units, name=name)
            if not sum(run.counts.values()):
                raise Problem("No supported measurements, activities or records found. Check the format and units.")
        except BAD_FORMAT as exc:
            raise Problem("Invalid or incomplete export. Check its format, units and dates.") from exc
    return {"id": run.id, "status": run.status, "notes": run.notes, **run.counts}


def parse_gzip(run, name, stream, zone, meta, remaining):
    ext = Path(Path(name).stem).suffix.lower()
    if ext not in (".fit", ".tcx", ".gpx"):
        raise Problem("Only FIT, TCX and GPX activity files can be gzip compressed.")
    with gzip.GzipFile(fileobj=stream) as compressed:
        data = compressed.read(min(MAX_MEMBER, max(0, remaining)) + 1)
    if len(data) > min(MAX_MEMBER, remaining):
        raise Problem("Expanded workout exceeds the archive size limit.")
    parse(run, ext, io.BytesIO(data), zone, len(data), meta)
    return len(data)


def parse(run, ext, stream, zone, size, meta=None, csv_units="metric", name=None):
    if ext not in FORMATS:
        raise Problem("Choose a FIT, TCX, GPX, Apple Health XML, CSV, JSON or ZIP export.")
    if ext != ".xml" and size > MAX_MEMBER:
        raise Problem("Split individual non-XML exports into files of at most 64 MiB.")
    if ext == ".fit":
        read_fit(run, stream, zone, meta, name=name)
    elif ext in (".tcx", ".gpx"):
        read_track(run, stream, zone, ext, meta)
    elif ext == ".xml":
        read_apple(run, stream, zone)
    elif ext == ".csv":
        index_activities(run, stream, zone, set(), csv_units)
    else:
        payload = json.load(stream)
        if isinstance(payload, dict) and "resourceType" in payload:
            read_fhir(run, payload)
        elif isinstance(payload, dict) and "RUNS" in payload:
            read_report(run, payload)
        elif isinstance(payload, dict) and "activity" in payload and "streams" in payload:
            read_strava(run, payload, zone)
        else:
            read_rows(run, payload, "JSON")


def index_activities(run, stream, zone, filenames, csv_units):
    rows = csv.DictReader(io.TextIOWrapper(stream, encoding="utf-8-sig", newline=""))
    headers = [k.strip().lower() for k in rows.fieldnames or []]
    by_file = {}
    for n, row in enumerate(rows, 2):
        try:
            if None in row:
                raise Problem("More values than columns.")
            data = {k.strip().lower(): v.strip() for k, v in row.items() if v and v.strip() not in ("", "--")}
            if not data:
                continue
            if "activity date" not in headers and "workoutday" not in headers and "activity type" not in headers:
                read_rows(run, [data], "CSV")
                continue
            strava = "activity date" in headers
            tp = "workoutday" in headers
            source = "Strava" if strava else "TrainingPeaks" if tp else "Garmin"
            sport = data.get("activity type", data.get("workouttype", "Workout"))
            title = data.get("activity name", data.get("title", sport))
            meta = running.metadata({"sport": sport, "title": title})
            if data.get("workout type", "").lower() in ("race", "1"):
                meta["race"] = True
            if data.get("grade adjusted distance"):
                meta["adjusted_distance"] = float(data["grade adjusted distance"])
            filename = Path(data.get("filename", "")).name
            if filename and filename in filenames:
                meta["external_id"] = data.get("activity id")
                by_file[filename] = meta
                continue
            raw_date = data.get("activity date", data.get("workoutday", data.get("date", "")))
            try:
                start = datetime.fromisoformat(raw_date)
            except ValueError:
                start = None
                for pattern in ("%b %d, %Y, %I:%M:%S %p", "%b %d, %Y, %H:%M:%S", "%m/%d/%Y", "%m/%d/%Y %H:%M"):
                    try:
                        start = datetime.strptime(raw_date, pattern)
                        break
                    except ValueError:
                        continue
                if not start:
                    raise Problem("Unrecognized activity date. Use the original FIT or TCX if localized.")
            if strava and not start.tzinfo:
                start = start.replace(tzinfo=ZoneInfo("UTC"))
            start = stamp(start, zone)
            info = {k: v for k, v in meta.items() if k != "adjusted_distance"}
            seconds = data.get("moving time") or data.get("elapsed time") or data.get("time")
            if tp:
                if not data.get("timetotalinhours"):
                    continue
                info["duration"] = float(data["timetotalinhours"]) * 60
            elif seconds and ":" in seconds:
                info["duration"] = sum(float(v) * 60**i for i, v in enumerate(reversed(seconds.split(":")))) / 60
            elif seconds:
                info["duration"] = float(seconds) / 60
            if not info.get("duration") or info["duration"] <= 0:
                run.warn(f"Row {n}: no recorded duration; retained only in original.")
                continue
            if ":" in raw_date:
                info["time"] = start.strftime("%H:%M:%S")
            dist = data.get("distanceinmeters", data.get("distance"))
            if dist:
                scale = .001 if tp or headers.count("distance") > 1 else (1.609344 if csv_units == "us" else 1)
                info["distance"] = float(dist.replace(",", "")) * scale
            for k, column in (("avg_hr", "average heart rate"), ("avg_hr", "avg hr"), ("avg_hr", "heartrateaverage"),
                              ("power", "average watts"), ("power", "avg power"), ("power", "poweraverage"),
                              ("elevation", "elevation gain"), ("effort", "rpe"), ("effort", "perceived exertion")):
                if data.get(column) and float(data[column].replace(",", "")) > 0:
                    info[k] = float(data[column].replace(",", ""))
            if source == "Garmin" and csv_units == "us" and "elevation" in info:
                info["elevation"] *= .3048
            run.add("activity", start.date().isoformat(), source, info, data.get("activity id"))
        except (Problem, ValueError) as exc:
            raise Problem(f"CSV row {n}: {exc}") from exc
    return by_file


def read_strava(run, payload, zone):
    a = payload["activity"]
    if not isinstance(a, dict):
        raise Problem("Missing Strava activity.")
    start = stamp(a.get("start_date") or a["start_date_local"].removesuffix("Z"), zone)
    pts = running.streams(payload["streams"])
    sport = a.get("sport_type", a.get("type", "Run"))
    row = {"title": a.get("name") or sport, "duration": (a.get("moving_time") or a.get("elapsed_time") or pts[-1][0]) / 60,
           "elapsed_seconds": a.get("elapsed_time") or None,
           "distance": a["distance"] / 1000 if a.get("distance") else None, "avg_hr": a.get("average_heartrate"),
           "power": a.get("average_watts"), "elevation": a.get("total_elevation_gain"), "race": a.get("workout_type") == 1}
    if a.get("trainer") and running.run_type(sport):
        row["run_type"] = "treadmill"
    workout(run, "Strava", start, sport, row, pts, adjusted=a.get("grade_adjusted_distance"),
            external=str(a["id"]) if "id" in a else None)


def read_report(run, payload):
    drifts = defaultdict(list)
    for d in payload.get("DRIFT", []):
        if isinstance(d, list):
            d = dict(zip(("date", "minutes", "drift", "miles", "race", "steady"), d, strict=True))
        if not isinstance(d, dict):
            raise Problem("Invalid DRIFT row.")
        drifts[valid_day(d["date"])].append(d)
    for row in payload["RUNS"]:
        if isinstance(row, list):
            row = dict(zip(("date", "type", "miles", "gap", "raw", "hr", "steady", "outlier", "race", "name"), row, strict=True))
        if not isinstance(row, dict) or row.get("type") not in (0, 1, 2):
            raise Problem("Expected a RUNS row with a 0, 1 or 2 terrain code.")
        day = valid_day(row["date"])
        miles = number(row["miles"], "Miles", 0, 5000)
        kind = ("road", "trail", "treadmill")[row["type"]]
        info = {"sport": "Running", "title": row.get("name") or "Run", "distance": miles * running.MILE / 1000,
                "run_type": kind, "steady": row["steady"], "outlier": row["outlier"], "race": row["race"],
                "steady_hr": row.get("hr") or None, "avg_hr": row.get("hr") or None,
                "raw_mps": row.get("raw") or None, "gap_mps": row.get("gap") or None, "gap_basis": "report"}
        if row.get("duration"):
            info["duration"] = row["duration"]
        elif row.get("raw"):
            info["duration"] = miles * running.MILE / number(row["raw"], "Raw speed", .001, 30) / 60
            info["estimated_duration"] = True
        else:
            raise Problem("RUNS needs raw speed or duration in minutes.")
        matches = [d for d in drifts[day] if abs(float(d["miles"]) - miles) < .01]
        if len(matches) == 1:
            d = matches[0]
            drifts[day].remove(d)
            info.update(steady_min=d["minutes"], drift_pct=d["drift"], drift_steady=d["steady"], drift_race=d["race"])
        uid = hashlib.sha256(store.encoded([day, row.get("name"), miles, kind, row.get("id", "")]).encode()).hexdigest()
        run.add("activity", day, "Run report", info, uid)
    if any(drifts.values()):
        run.warn("Unmatched or ambiguous DRIFT rows were kept only in the original.")
    for row in payload.get("WEEKS", []):
        day, miles = (row["date"], row["miles"]) if isinstance(row, dict) else row
        if datetime.fromisoformat(valid_day(day)).weekday() != 0:
            raise Problem("WEEKS must use Monday dates.")
        run.add("run_week", day, "Run report", {"miles": miles}, day)


def read_rows(run, payload, source, *, api=False):
    if isinstance(payload, dict) and ("days" in payload or "activities" in payload):
        if set(payload) - {"days", "activities"}:
            raise Problem("Only days and activities are accepted in this envelope.")
        for key, kind in (("days", "daily"), ("activities", "activity")):
            rows = payload.get(key, [])
            if not isinstance(rows, list):
                raise Problem(f"{key} must be an array.")
            for row in rows:
                if not isinstance(row, dict):
                    raise Problem("Expected a record.")
                read_rows(run, [row | {"kind": kind}], source, api=api)
        return
    rows = payload if isinstance(payload, list) else [payload]
    for row in rows:
        if not isinstance(row, dict):
            raise Problem("Expected a list of data records.")
        day = valid_day(row.get("day", row.get("date")))
        kind = row.get("kind", "activity" if "sport" in row else "daily")
        allowed = ("daily", "activity") if api else ("daily", "activity", "lab", "panel", "record")
        if kind not in allowed:
            raise Problem("Unsupported type in this import.")
        if kind in ("daily", "activity"):
            known = (DAILY.keys() | {"step_hours"} if kind == "daily" else ACTIVITY.keys() | RUN_FIELDS |
                     {"sport", "time", "title", "note", "trace", "blocks", "streams", "grade_adjusted_distance", "best_efforts",
                      "laps", "stats"})
            unknown = set(row) - known - {"day", "date", "kind", "external_id"}
            if unknown:
                raise Problem(f"Unknown {kind} field: {sorted(unknown)[0][:50]}. Use the import template.")
        external = row.get("external_id")
        if external is not None:
            external = text(external, "External ID", 200)
        elif kind not in ("activity", "daily"):
            external = hashlib.sha256(store.encoded(row).encode()).hexdigest()
        if kind == "activity":
            text(row.get("sport"), "Sport")
            if row.get("title") is not None:
                text(row["title"], "Title", 200, False)
            running.metadata(row)
            if "streams" in row:
                running.enrich(row, running.streams(row["streams"]), row.get("grade_adjusted_distance"))
        run.add(kind, day, source, row, external)


def fhir_object(value):
    if not isinstance(value, dict):
        raise Problem("Expected a FHIR JSON object.")
    return value


def code_label(code, default):
    code = fhir_object(code)
    coding = (code.get("coding") or [{}])[0]
    return code.get("text") or fhir_object(coding).get("display") or default


def read_fhir(run, payload):
    resources = ([fhir_object(e).get("resource") for e in payload.get("entry", [])]
                 if payload["resourceType"] == "Bundle" else [payload])
    ignored = 0
    for resource in resources:
        if not isinstance(resource, dict):
            ignored += 1
            continue
        kind = resource.get("resourceType")
        dated = (resource.get("effectiveDateTime") or resource.get("issued") or resource.get("recordedDate")
                 or resource.get("date") or resource.get("authoredOn") or fhir_object(resource.get("effectivePeriod", {})).get("start"))
        if not dated or resource.get("status") in ("cancelled", "entered-in-error"):
            ignored += 1
            continue
        day = valid_day(dated[:10])
        code = resource.get("code", resource.get("medicationCodeableConcept", {}))
        title = code_label(code, kind)
        key = f"{kind}:{resource.get('id') or hashlib.sha256(store.encoded(resource).encode()).hexdigest()}"
        if kind == "Observation":
            saved = False
            for idx, obs in enumerate([resource, *resource.get("component", [])]):
                q = fhir_object(fhir_object(obs).get("valueQuantity", {}))
                if "value" not in q or q.get("comparator") or not (q.get("unit") or q.get("code")):
                    continue
                label = code_label(obs.get("code", {}), title)
                ref = fhir_object((obs.get("referenceRange") or [{}])[0])
                unit = q.get("unit") or q["code"]
                lab = {"title": label, "value": q["value"], "unit": unit}
                for coding in obs.get("code", {}).get("coding", []):
                    if fhir_object(coding).get("system") == "http://loinc.org":
                        lab["loinc"] = coding.get("code")
                        break
                for bound in ("low", "high"):
                    b = fhir_object(ref.get(bound, {}))
                    if (b.get("unit") or b.get("code") or unit) == unit:
                        lab[bound] = b.get("value")
                run.add("lab", day, "FHIR", lab, f"{key}:{idx}")
                saved = True
            ignored += int(not saved)
        elif kind in ("Condition", "DiagnosticReport", "DocumentReference", "MedicationRequest"):
            note = resource.get("conclusion") or resource.get("description") or f"FHIR {kind} - see original file"
            run.add("record", day, "FHIR", {"title": title, "note": note}, key)
        else:
            ignored += 1
    if ignored:
        run.notes.append(f"{ignored} unsupported or undated FHIR resources kept only in the original.")


def stamp(value, zone):
    d = datetime.fromisoformat(value) if isinstance(value, str) else value
    return d.replace(tzinfo=zone) if d.tzinfo is None else d.astimezone(zone)


def workout(run, source, start, sport, data, samples=None, meta=None, adjusted=None, external=None, day=None):
    row = {k: v for k, v in data.items() if v is not None}
    row["time"] = start.strftime("%H:%M:%S")
    row["sport"] = str(sport or "Workout").replace("_", " ").title()
    if meta:
        if row.get("run_type") in ("trail", "treadmill") and meta.get("run_type") == "road":
            meta = {**meta, "run_type": row["run_type"]}
        row.update({k: v for k, v in meta.items() if k not in ("adjusted_distance", "external_id")})
        adjusted = meta.get("adjusted_distance")
        external = meta.get("external_id")
        source = "Strava"
    running.metadata(row)
    if samples:
        running.enrich(row, samples, adjusted)
    run.add("activity", day or start.date().isoformat(), source, row, external)


COROS_FILE = re.compile(r"(\d{12,24})(?:_[0-9a-f]+)?\.fit", re.I)


def coros_link(run, name, coros_id):
    """The COROS activity a FIT file belongs to: COROS exports name files <labelId>.fit."""
    if not coros_id and name:
        m = COROS_FILE.fullmatch(Path(name).name)
        coros_id = m[1] if m else None
    if not coros_id:
        return None
    row = run.db.execute("SELECT day FROM entries WHERE kind='activity' AND source='COROS' AND external=?",
                         (coros_id,)).fetchone()
    return (coros_id, row["day"]) if row else None


def provider_link(run, name, coros_id=None, provider=None):
    """Link an imported/downloaded FIT file to its cloud activity summary (COROS, Garmin, Intervals.icu, etc.)."""
    if provider:
        cid, source, ext_id = provider
        if cid == "coros":
            coros_id = ext_id
        elif ext_id:
            row = run.db.execute(
                "SELECT day FROM entries WHERE kind='activity' AND source=? AND external=?",
                (source, str(ext_id)),
            ).fetchone()
            if row:
                pid = f"{cid}:{ext_id}"
                return (None, pid, pid, row["day"])
    link = coros_link(run, name, coros_id)
    if link:
        return (link[0], f"coros:{link[0]}", f"coros:{link[0]}", link[1])
    return None


def read_fit(run, stream, zone, meta=None, name=None, coros_id=None, provider=None):
    points = []
    sessions = []
    laps = []
    with fitdecode.FitReader(stream, check_crc=fitdecode.CrcCheck.RAISE,
                             error_handling=fitdecode.ErrorHandling.WARN) as fit:  # COROS writes some off-spec field sizes; CRC still guards integrity
        for frame in fit:
            if frame.frame_type != fitdecode.FIT_FRAME_DATA or frame.name not in ("session", "record", "lap"):
                continue
            f = {field.name: field.value for field in frame.fields if field.value is not None}
            if frame.name == "session":
                sessions.append(f)
            elif frame.name == "lap":
                laps.append(f)
            elif f.get("timestamp"):
                lat, lon = f.get("position_lat"), f.get("position_long")
                cadence = f.get("cadence")
                if cadence is not None:
                    cadence += f.get("fractional_cadence") or 0
                # Indexes 0-9 are shared with TCX/GPX/stream samples; cadence, temperature and running form
                # (ground contact ms, vertical oscillation mm, vertical ratio %, balance % left) are FIT extras.
                points.append((f["timestamp"], f.get("heart_rate"), f.get("enhanced_altitude", f.get("altitude")),
                               lat * 180 / 2**31 if lat is not None else None,
                               lon * 180 / 2**31 if lon is not None else None,
                               f.get("distance"), f.get("enhanced_speed", f.get("speed")), f.get("power"), True, None,
                               cadence, f.get("temperature"), measured(f.get("stance_time")),
                               measured(f.get("vertical_oscillation")), measured(f.get("vertical_ratio")),
                               left_share(f.get("stance_time_balance"))))
    if not sessions and len(points) > 1:
        sessions.append({"start_time": points[0][0], "timestamp": points[-1][0]})
    if not sessions:
        raise Problem("FIT contains no activity sessions.")
    for f in sessions:
        start = f.get("start_time") or (points and points[0][0])
        end = f.get("timestamp") or (points and points[-1][0])
        if not start or not end:
            raise Problem("FIT session is missing its timestamps.")
        samples = [[(p[0] - start).total_seconds(), *p[1:]] for p in points if start <= p[0] <= end]
        # FIT stores running cadence per leg; double it to steps per minute like watches show.
        steps = 2 if str(f.get("sport", "")).lower() in ("running", "walking", "hiking") else 1
        for s in samples:
            if s[10] is not None:
                s[10] *= steps
        seconds = f.get("total_timer_time") or f.get("total_elapsed_time") or (end - start).total_seconds()
        data = {"duration": seconds / 60, "elapsed_seconds": f.get("total_elapsed_time") or (end - start).total_seconds() or None,
                "distance": f["total_distance"] / 1000 if "total_distance" in f else None,
                "avg_hr": f.get("avg_heart_rate") or None, "max_hr": f.get("max_heart_rate") or None,
                "kcal": f.get("total_calories"), "elevation": f.get("total_ascent"),
                "cadence": avg_cadence(f, steps),
                "power": f.get("avg_power"), "stats": fit_stats(f, steps),
                "laps": [fit_lap(lap, start, steps) for lap in laps
                         if lap.get("start_time") and start <= lap["start_time"] <= end][:500] or None}
        if f.get("sub_sport") in ("trail", "treadmill"):
            data["run_type"] = f["sub_sport"]
        link = provider_link(run, name, coros_id, provider) if len(sessions) == 1 and not meta else None
        if link:  # Keyed by provider ID and dated as the provider dates it (local time where recorded)
            cid, pid, ext, linked_day = link
            if cid:
                data["coros_id"] = cid
            data["provider_id"] = pid
        workout(run, "FIT", stamp(start, zone), f.get("sport"), data, samples, meta,
                external=link[2] if link else None, day=link[3] if link else None)


def measured(value):
    """A running-form reading, or None for a missing one: sensors write zero while they have no reading."""
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 < value < 1e5 else None


def avg_cadence(f, steps):
    # Running files name this avg_running_cadence (strides per leg); others avg_cadence.
    value = f.get("avg_running_cadence", f.get("avg_cadence"))
    return (value + (f.get("avg_fractional_cadence") or 0)) * steps if value else None


def fit_stats(f, steps):
    pick = lambda *names: next((f[n] for n in names if f.get(n) is not None), None)
    stats = {"avg_speed": pick("enhanced_avg_speed", "avg_speed"), "max_speed": pick("enhanced_max_speed", "max_speed"),
             "descent": f.get("total_descent"), "max_power": f.get("max_power"),
             "normalized_power": f.get("normalized_power"), "tss": f.get("training_stress_score"),
             "aerobic_te": f.get("total_training_effect"), "anaerobic_te": f.get("total_anaerobic_training_effect"),
             "avg_temp": f.get("avg_temperature"), "max_temp": f.get("max_temperature"),
             "max_cadence": (pick("max_running_cadence", "max_cadence") or 0) * steps or None,
             "vertical_oscillation": f.get("avg_vertical_oscillation"), "ground_contact": f.get("avg_stance_time"),
             "step_length": f.get("avg_step_length"), "vertical_ratio": f.get("avg_vertical_ratio"),
             "balance": left_share(f.get("avg_stance_time_balance")),
             "strides": f.get("total_strides"), "elapsed": f.get("total_elapsed_time"),
             "moving": f.get("total_moving_time")}
    stats = {k: float(v) for k, v in stats.items() if isinstance(v, (int, float)) and math.isfinite(v)}
    return stats or None


def fit_lap(lap, start, steps):
    pick = lambda *names: next((lap[n] for n in names if lap.get(n) is not None), None)
    row = {"start": (lap["start_time"] - start).total_seconds(), "seconds": pick("total_timer_time", "total_elapsed_time"),
           "distance": lap.get("total_distance"), "avg_hr": lap.get("avg_heart_rate"), "max_hr": lap.get("max_heart_rate"),
           "speed": pick("enhanced_avg_speed", "avg_speed"), "max_speed": pick("enhanced_max_speed", "max_speed"),
           "cadence": avg_cadence(lap, steps), "power": lap.get("avg_power"),
           "ascent": lap.get("total_ascent"), "descent": lap.get("total_descent"),
           "ground_contact": measured(lap.get("avg_stance_time")), "vertical_ratio": measured(lap.get("avg_vertical_ratio")),
           "balance": left_share(lap.get("avg_stance_time_balance"))}
    for key, name, scale in (("stride", "avg_step_length", 1000), ("vertical_oscillation", "avg_vertical_oscillation", 10)):
        if measured(lap.get(name)):
            row[key] = lap[name] / scale  # Millimetres to the metres and centimetres a lap table shows.
    return {k: float(v) for k, v in row.items() if isinstance(v, (int, float)) and math.isfinite(v)}


def read_track(run, stream, zone, ext, meta=None):
    root = XML.parse(stream).getroot()
    for el in root.iter():
        el.tag = el.tag.split("}")[-1]
    tcx = ext == ".tcx"
    activities = root.findall(".//Activity" if tcx else ".//trk")
    if not activities:
        raise Problem("No recorded activities found. A route without timestamps is not a workout.")
    for activity in activities:
        laps = activity.findall("Lap")
        title = activity.findtext("name") or ""
        sport = activity.get("Sport") or activity.findtext("type") or ("Running" if running.run_type(title) else "Workout")
        start = activity.findtext("Id") or (laps[0].get("StartTime") if laps else None)
        start = stamp(start, zone) if start else None
        samples, rates = [], []
        previous = last_alt = None
        km = gain = 0
        for point in activity.iter("Trackpoint" if tcx else "trkpt"):
            timestamp = point.findtext("Time" if tcx else "time")
            if not timestamp:
                continue
            t = stamp(timestamp, zone)
            start = start or t
            hr = point.findtext("HeartRateBpm/Value" if tcx else ".//hr")
            alt = point.findtext("AltitudeMeters" if tcx else "ele")
            lat, lon = ((point.findtext("Position/LatitudeDegrees"), point.findtext("Position/LongitudeDegrees"))
                        if tcx else (point.get("lat"), point.get("lon")))
            if lat is not None and lon is not None:
                lat, lon = float(lat), float(lon)
                if previous:
                    km += running.haversine(previous, (lat, lon))
                previous = (lat, lon)
            if alt:
                alt = float(alt)
                if last_alt is not None:
                    gain += max(0, alt - last_alt)
                last_alt = alt
            if hr and float(hr) > 0:
                rates.append(float(hr))
            metres = point.findtext("DistanceMeters")
            speed = point.findtext(".//Speed") or point.findtext(".//speed")
            power = point.findtext(".//Watts") or point.findtext(".//power")
            samples.append([t.timestamp() - start.timestamp(), float(hr) if hr else None, alt, lat, lon,
                            float(metres) if metres else None, float(speed) if speed else None,
                            float(power) if power else None, True, None])
        seconds = sum(float(lap.findtext("TotalTimeSeconds", 0)) for lap in laps)
        seconds = seconds or (samples[-1][0] if samples else 0)
        if not start or not seconds:
            raise Problem("Workout needs recorded time or lap duration, not just a route.")
        distance = sum(float(lap.findtext("DistanceMeters", 0)) for lap in laps) / 1000
        kcal = sum(float(lap.findtext("Calories", 0)) for lap in laps)
        if not rates:
            rates = [float(v.text) for v in activity.findall("Lap/AverageHeartRateBpm/Value")]
        workout(run, ext[1:].upper(), start, sport, {
            "duration": seconds / 60, "distance": distance or km or None,
            "avg_hr": round(fmean(rates)) if rates else None, "kcal": kcal or None,
            "elevation": round(gain) if last_alt is not None else None,
            "title": activity.findtext("name") or None,
        }, samples, meta)


APPLE = {
    "StepCount": ("steps", "sum"), "ActiveEnergyBurned": ("kcal", "sum"),
    "AppleExerciseTime": ("exercise", "sum"), "HeartRate": ("hr", "mean"),
    "RestingHeartRate": ("rhr", "mean"), "HeartRateVariabilitySDNN": ("hrv", "mean"),
    "RespiratoryRate": ("respiration", "mean"), "OxygenSaturation": ("spo2", "mean"),
    "VO2Max": ("vo2", "mean"), "BodyMass": ("weight", "last"), "BloodGlucose": ("glucose", "mean"),
    "DistanceWalkingRunning": ("walk", "sum"), "DistanceCycling": ("bike", "sum"),
    "DistanceSwimming": ("swim", "sum"),
}


def converted(value, unit):
    return float(value) * {"mi": 1.609344, "m": .001, "yd": .0009144, "ft": .0003048,
                           "lb": .45359237, "kJ": 1 / 4.184, "mmol/L": 18.016, "s": 1 / 60,
                           "hr": 60, "h": 60}.get(unit, 1)


def union_minutes(spans):
    end = total = 0
    for a, b in sorted(spans):
        total += max(0, b - max(end, a))
        end = max(b, end)
    return round(total / 60, 2)


def read_apple(run, stream, zone):
    # Apple exports include a DTD. Allow its declarations, never entities or external reads.
    it = XML.iterparse(stream, events=("start", "end"))
    _, root = next(it)
    if root.tag != "HealthData":
        raise Problem("Expected Apple's HealthData export.xml.")
    aggregates = defaultdict(dict)
    sleep = defaultdict(list)
    pulses = defaultdict(lambda: defaultdict(lambda: array("d")))
    step_hours = defaultdict(lambda: [None] * 24)
    skipped = 0
    for event, el in it:
        if event != "end" or el.tag not in ("Record", "Workout", "Correlation", "ActivitySummary", "ClinicalRecord"):
            continue
        r = el.attrib
        if el.tag == "Workout":
            start = stamp(r["startDate"], zone)
            sport = r["workoutActivityType"].removeprefix("HKWorkoutActivityType")
            values = {"duration": converted(r["duration"], r.get("durationUnit", "min"))
                      if r.get("duration") else (stamp(r["endDate"], zone).timestamp() - start.timestamp()) / 60}
            for key, name in (("totalDistance", "distance"), ("totalEnergyBurned", "kcal")):
                if key in r:
                    values[name] = converted(r[key], r.get(key + "Unit"))
            for stat in el.findall("WorkoutStatistics"):
                s = stat.attrib
                kind = s["type"].removeprefix("HKQuantityTypeIdentifier")
                if kind.startswith("Distance") and "sum" in s:
                    values.setdefault("distance", converted(s["sum"], s.get("unit")))
                elif kind == "ActiveEnergyBurned" and "sum" in s:
                    values.setdefault("kcal", converted(s["sum"], s.get("unit")))
                elif kind == "HeartRate" and s.get("average"):
                    values["avg_hr"] = float(s["average"])
            if values["duration"] > 0:
                workout(run, "Apple Health", start, re.sub(r"(?<=[a-z])(?=[A-Z])", " ", sport), values)
        elif el.tag == "Record":
            kind = r.get("type", "").removeprefix("HKQuantityTypeIdentifier")
            source = r.get("sourceName", "Apple Health")
            if kind == "HKCategoryTypeIdentifierSleepAnalysis":
                stage = r["value"].removeprefix("HKCategoryValueSleepAnalysis")
                if stage.startswith("Asleep") or stage == "Awake":
                    a, b = stamp(r["startDate"], zone), stamp(r["endDate"], zone)
                    sleep[source].append((a.timestamp(), b.timestamp(), stage))
            elif kind in APPLE and r.get("value") is not None:
                key, method = APPLE[kind]
                when = stamp(r["startDate"], zone)
                bucket = aggregates[when.date().isoformat()].setdefault(key, {})
                v = converted(r["value"], r.get("unit"))
                if key == "spo2" and v <= 1:
                    v *= 100
                if key in DAILY and not DAILY[key][0] <= v <= DAILY[key][1]:
                    skipped += 1
                else:
                    if key == "hr":
                        pulses[when.date()][source].extend((when.timestamp(), v))
                    elif key == "steps":
                        hours = step_hours[(when.date().isoformat(), source)]
                        hours[when.hour] = (hours[when.hour] or 0) + v
                    total, n, last = bucket.get(source, (0, 0, 0))
                    if method == "last":
                        if when.timestamp() >= last:
                            bucket[source] = (v, 1, when.timestamp())
                    else:
                        bucket[source] = (total + v, n + 1 if method == "mean" else 1, 0)
            else:
                skipped += 1
        el.clear()
        root.clear()

    for source, spans in sleep.items():
        sessions = []
        end = 0
        for a, b, stage in sorted(spans):
            if not sessions or a > end + 3 * 3600:
                sessions.append([])
            sessions[-1].append((a, b, stage))
            end = max(end, b)
        for session in sessions:
            wake = datetime.fromtimestamp(max(s[1] for s in session), zone).date()
            day = wake.isoformat()
            dates = (wake - timedelta(days=1), wake)
            candidates = {name for d in dates for name in pulses.get(d, {})}
            for name in sorted(candidates, key=lambda name: (name != source, "coros" not in name.lower(), name)):
                samples = (pulses.get(d, {}).get(name, ()) for d in dates)
                lowest = overnight.asleep_minimum(session, ((v[i], v[i+1]) for v in samples for i in range(0, len(v), 2)))
                if lowest is not None:
                    lows = aggregates[day].setdefault("sleep_hr_min", {})
                    lows[source] = (min(lowest, lows.get(source, (lowest,))[0]), 1, 0)
                    break
            for k, stage in (("sleep", None), ("deep", "AsleepDeep"), ("light", "AsleepCore"),
                             ("rem", "AsleepREM"), ("awake", "Awake")):
                slots = [(a, b) for a, b, s in session if (s == stage if stage else s.startswith("Asleep"))]
                if slots:
                    bucket = aggregates[day].setdefault(k, {})
                    bucket[source] = (bucket.get(source, (0,))[0] + union_minutes(slots), 1, 0)
    for day, fields in aggregates.items():
        row = {}
        sleep_source = None
        for key in sorted(fields, key=lambda k: k != "sleep"):
            sources = fields[key]
            if not sources:
                continue
            if key in ("deep", "rem", "light", "awake", "sleep_hr_min"):
                if sleep_source not in sources:
                    continue
                preferred = sleep_source
            else:
                # Never add the same day of iPhone steps to the watch's steps.
                preferred = max(sources, key=lambda s: ("coros" in s.lower(), sources[s][1], sources[s][0]))
            if key == "sleep":
                sleep_source = preferred
            total, count, _ = sources[preferred]
            row[key] = round(total / count, 3)
            if key == "steps":
                bins = step_hours[day, preferred]
                if all(v is None or float(v).is_integer() for v in bins):
                    row["step_hours"] = bins
        if any(k in row for k in ("walk", "bike", "swim")):
            row["distance"] = sum(row.pop(k, 0) for k in ("walk", "bike", "swim"))
        if row:
            run.add("daily", day, "Apple Health", row)
    if skipped:
        run.notes.append(f"{skipped:,} other or out-of-range Apple samples retained in the original file.")
