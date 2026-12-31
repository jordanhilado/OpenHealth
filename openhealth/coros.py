"""One consenting COROS account, using COROS's public OAuth and read-only MCP tools."""

import base64
import hashlib
import hmac
import io
import json
import re
import secrets
import time
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests
from cryptography.fernet import Fernet, InvalidToken

from . import ingest, insights, overnight, store
from .model import DAILY, Problem, left_share, today, valid_day

REGIONS = {key: f"https://mcp{key}.coros.com" for key in ("us", "eu", "cn")}
SCOPE = "openid offline_access mcp.tools"
TOOLS = ("queryDailyHealthData", "querySleepOverview", "querySleepHrv", "querySportRecords",
         "queryEvoLab", "queryHealthCheckTimeSeries")
PREVIOUS = ("querySleepData", "queryRestingHeartRate", "queryAvgHeartRate", "queryStressLevel",
            "queryFitnessAssessmentOverview", "queryRecoveryStatus", "queryTrainingLoadAssessment")
EXTRAS = ("querySleepStages", "queryHeartRateTimeSeries", "queryStressTimeSeries",
          "queryMenstruationCycles", "queryPersonalRecords", "queryActivitySummary",
          "queryActivityDetail", "queryActivityLapData", "queryCustomActivityLapData", "queryActivityMarkers",
          "queryTrainingSchedule", "queryTrainingPlanLibrary", "queryTrainingPlanDetails", "queryWorkoutLibrary",
          "queryWorkoutDetails", "queryScheduledWorkoutDetails", "queryRoutes", "queryMapMarkers",
          "queryDevices", "queryUserInfo", "downloadActivityFitFiles")


def post(base, path, **kw):
    try:
        with requests.post(base + path, timeout=(8, 35), allow_redirects=False, stream=True, **kw) as resp:
            if resp.status_code not in (200, 201):
                hint = {401: " Reconnect COROS.", 429: " Rate limit reached. Try again later."}
                raise Problem(f"COROS {path} returned HTTP {resp.status_code}.{hint.get(resp.status_code, '')}", 502)
            data = bytearray()
            for chunk in resp.iter_content(65536):
                data.extend(chunk)
                if len(data) > 32 * 1024**2:
                    raise Problem("COROS reply too large. Request a shorter period.", 502)
            if path == "/oauth2/revoke":
                return {}
            if "text/event-stream" in resp.headers.get("Content-Type", ""):
                for event in bytes(data).decode().replace("\r\n", "\n").split("\n\n"):
                    lines = [s[5:].strip() for s in event.splitlines() if s.startswith("data:")]
                    if lines:
                        obj = json.loads("\n".join(lines))
                        if isinstance(obj, dict) and "id" in obj:
                            return obj
                raise Problem("COROS returned no MCP response.", 502)
            obj = json.loads(data)
            if not isinstance(obj, dict):
                raise Problem("Unexpected COROS response.", 502)
            return obj
    except (requests.RequestException, ValueError) as exc:
        raise Problem(f"Cannot read COROS {path}. Check connectivity and the selected region.", 502) from exc


def seal(db, key, field, value):
    store.put(db, field, Fernet(key).encrypt(store.encoded(value).encode()).decode())


def unseal(db, key, field):
    content = store.get(db, field)
    if not content:
        raise Problem("Connect COROS before syncing.", 409)
    try:
        return json.loads(Fernet(key).decrypt(content))
    except InvalidToken as exc:
        raise Problem("Cannot unlock COROS authorization. Reconnect your account.", 409) from exc


def authorize(db, key, region, origin, sid):
    if not isinstance(region, str) or region not in REGIONS:
        raise Problem("Choose your COROS account region.")
    base = REGIONS[region]
    redirect = origin + "/coros/callback"
    client = store.get(db, "coros_client", {})
    if client.get("region") != region or client.get("redirect") != redirect:
        registered = post(base, "/connect/register", json={
            "client_name": "OpenHealth", "redirect_uris": [redirect], "response_types": ["code"],
            "grant_types": ["authorization_code", "refresh_token"], "scope": SCOPE,
            "token_endpoint_auth_method": "none",
        })
        if not registered.get("client_id"):
            raise Problem("COROS did not register the client. Check your public origin.", 502)
        client = {"region": region, "redirect": redirect, "id": registered["client_id"]}
        store.put(db, "coros_client", client)
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    state = secrets.token_urlsafe(32)
    seal(db, key, "pending", client | {"state": state, "verifier": verifier, "sid": sid, "created": time.time()})
    params = {"response_type": "code", "client_id": client["id"], "redirect_uri": redirect,
              "scope": SCOPE, "code_challenge": challenge, "code_challenge_method": "S256",
              "state": state, "resource": base + "/mcp"}
    return requests.Request("GET", base + "/oauth2/authorize", params=params).prepare().url


def token(db, key, client, fields):
    base = REGIONS[client["region"]]
    result = post(base, "/oauth2/token", data={"client_id": client["id"], "resource": base + "/mcp", **fields})
    if not result.get("access_token"):
        raise Problem("COROS did not grant access. Reconnect COROS.", 502)
    value = {"region": client["region"], "id": client["id"], "access": result["access_token"],
             "refresh": result.get("refresh_token") or client.get("refresh"),
             "expires": time.time() + int(result.get("expires_in", 3600))}
    seal(db, key, "coros", value)
    db.commit()
    return value


def exchange(db, key, args, sid):
    db.execute("BEGIN IMMEDIATE")
    pending = unseal(db, key, "pending")
    state = args.get("state", "")
    if (not sid or pending["sid"] != sid or not state.isascii()
            or not hmac.compare_digest(state, pending["state"]) or time.time() - pending["created"] > 600):
        raise Problem("Invalid or expired COROS request. Start again from Data sources.")
    db.execute("DELETE FROM settings WHERE key='pending'")
    db.commit()
    if not args.get("code") or args.get("error"):
        raise Problem("Authorization canceled or declined. No new account was connected.")
    token(db, key, pending, {"grant_type": "authorization_code", "code": args["code"],
                             "redirect_uri": pending["redirect"], "code_verifier": pending["verifier"]})


def disconnect(db, key, online=True):
    revoked = True
    if store.get(db, "coros"):
        try:
            if not online:
                raise Problem("Offline")
            auth = unseal(db, key, "coros")
            for name in ("refresh", "access"):
                if auth[name]:
                    post(REGIONS[auth["region"]], "/oauth2/revoke",
                         data={"client_id": auth["id"], "token": auth[name], "token_type_hint": name + "_token"})
        except Problem:
            revoked = False
    db.execute("DELETE FROM settings WHERE key IN ('pending','coros','coros_client','coros_history')")
    return revoked


class Client:
    def __init__(self, db, key):
        auth = unseal(db, key, "coros")
        if auth["expires"] < time.time() + 90:
            if not auth["refresh"]:
                raise Problem("Access expired. Reconnect COROS.", 409)
            auth = token(db, key, auth, {"grant_type": "refresh_token", "refresh_token": auth["refresh"]})
        self.base = REGIONS[auth["region"]]
        self.headers = {"Authorization": "Bearer " + auth["access"], "Accept": "application/json, text/event-stream",
                        "Accept-Language": "en"}
        self.next_id = 0
        self.version = "2025-06-18"
        info = self.rpc("initialize", {"protocolVersion": self.version, "capabilities": {},
                                       "clientInfo": {"name": "OpenHealth", "version": "1.0"}})
        self.headers["MCP-Protocol-Version"] = info.get("protocolVersion", self.version)

    def rpc(self, method, params):
        self.next_id += 1
        data = post(self.base, "/mcp", headers=self.headers,
                    json={"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params})
        if data.get("id") != self.next_id or "error" in data or not isinstance(data.get("result"), dict):
            raise Problem("COROS could not complete the MCP query.", 502)
        result = data["result"]
        if result.get("isError"):
            raise Problem("COROS rejected this tool or date range.", 502)
        return result

    def call(self, name, args):
        if name not in TOOLS + EXTRAS + PREVIOUS:
            raise Problem("This connector only reads approved data types.")
        return self.rpc("tools/call", {"name": name, "arguments": args})

    def catalog(self):
        cursor, tools = None, {}
        for _ in range(10):
            page = self.rpc("tools/list", {"cursor": cursor} if cursor else {})
            for tool in page.get("tools", []):
                if tool.get("name") in TOOLS + PREVIOUS:
                    tools[tool["name"]] = tool.get("inputSchema", {}).get("properties", {})
            cursor = page.get("nextCursor")
            if not cursor:
                break
        if not tools:
            raise Problem("COROS advertised no supported read tools. Check your authorization.", 502)
        return tools


def requests_for(catalog, first, last, today_date):
    """COROS consolidated several read tools in December 2026. Respect regional rollouts."""
    window = {"startDate": first.strftime("%Y%m%d"), "endDate": last.strftime("%Y%m%d")}
    names = list(TOOLS)
    if "querySleepOverview" not in catalog:
        names.append("querySleepData")
    if "metrics" not in catalog.get("queryDailyHealthData", {}):
        names += ["queryRestingHeartRate", "queryAvgHeartRate", "queryStressLevel"]
    if "queryEvoLab" not in catalog:
        names += ["queryFitnessAssessmentOverview", "queryRecoveryStatus", "queryTrainingLoadAssessment"]
    for name in names:
        if name not in catalog:
            continue
        fields = catalog[name]
        if not fields or "startDate" in fields:
            args = window.copy()
        elif last == today_date:
            args = {"days": (last - first).days + 1} if "days" in fields else {}
        else:
            continue
        if name == "querySportRecords":
            args["limit"] = 100
        yield name, args
        if name == "queryEvoLab" and "section" in fields:
            yield name, args | {"section": "recovery"}
        if name == "queryDailyHealthData" and "metrics" in fields:
            yield name, args | {"metrics": "weight"}


def duration(value):
    s = str(value).lower().strip()
    if re.fullmatch(r"\d+:\d{2}(:\d{2})?", s):
        parts = list(map(int, s.split(":")))
        return (parts[0] * 60 + parts[1] + parts[2] / 60) if len(parts) == 3 else parts[0] + parts[1] / 60
    h = re.search(r"([\d.]+)\s*h", s)
    m = re.search(r"([\d.]+)\s*m", s)
    if h or m:
        return float(h[1] if h else 0) * 60 + float(m[1] if m else 0)
    return scalar(value)


def scalar(value):
    match = re.match(r"\s*([+-]?\d+(?:\.\d+)?)", str(value).replace(",", ""))
    return float(match[1]) if match else None


LABELS = {
    "sleep_hr_min": "lowesthrinsleep lowestheartrateduringsleep minsleephr sleepminhr minimumsleepheartrate sleepminheartrate lowestsleepheartrate minsleepheartrate sleephrmin",
    "steps": "steps stepcount totalsteps dailysteps", "stress": "stress avgstress averagestress stresslevel averagestresslevel",
    "hrv": "hrv avghrv averagehrv dailyhrv dailyaveragehrv sleephrv dailyavghrv avgsleephrv hrvavg",
    "rhr": "rhr restinghr restingheartrate resthr restinghrbpm testrhr",
    "hr": "hr avgheartrate averageheartrate avghr heartrateavg",
    "sleep_score": "sleepscore", "sleep": "mainsleepasleep mainsleep sleepduration sleepminutes sleep dailysleep",
    "rem": "rem remsleep remminutes", "light": "lightsleep lightminutes light",
    "deep": "deepsleep deepminutes deep", "awake": "awake awaketime awakeminutes",
    "kcal": "calories caloriesburned activecalories kcal", "exercise": "exercise exercisetime exerciseminutes",
    "respiration": "respiratoryrate respiration breathingrate", "spo2": "bloodoxygen spo2 oxygensaturation",
    "vo2": "vo2max vo2", "weight": "weight weightkg", "recovery": "recovery recoverypercentage recoverypercent recoverystatus",
    "load": "trainingload load", "distance": "distancekm",
}
FIELD = {alias: key for key, aliases in LABELS.items() for alias in aliases.split()}
DAY = re.compile(r"(?<!\d)(20\d\d)[-/]?(\d\d)[-/]?(\d\d)(?!\d)")


def extract_day(value):
    m = DAY.search(str(value))
    return valid_day("-".join(m.groups())) if m else None


def keyname(key):
    key = re.sub(r"\s*\((?:bpm|ms|kcal|kg|%|br/min)\)", "", key.lower())
    return re.sub("[^a-z0-9]", "", key.replace("₂", "2"))


QUALIFIED = re.compile(r"^(avg|average|min|max)\s+(\d.*)$", re.I)
LABELLED = re.compile(r"^([A-Za-z][A-Za-z0-9₂ -]*?)\s+(\d[\d.,:]*\s*[^\s,]*)$")


def fields_from_text(content, sport=False):
    """Parse COROS's plain-text replies: dated sections of `Label: value` cells, `|` rows,
    `Label: Avg 59 bpm | Min 40 bpm` groups, `VO2max 63, threshold HR 164 bpm` lists,
    and `Recovery — range` documents whose dated lines hold a bare value."""
    current = {}
    headings = None
    title = None
    for line in content.splitlines():
        line = line.strip(" \t*#`")
        if not line or re.match(r"timestamp\s*=", line):
            continue  # per-sample series lines are not daily summaries
        if title is None:
            heading = re.match(r"^([A-Za-z][^—–|:]*?)\s*[—–]", line)
            unit = re.search(r"\([^()]*\)\s*$", line)  # keep it so keyname drops only known units, e.g. (kg)
            title = heading[1] + (" " + unit[0].strip() if unit else "") if heading else ""
        cells = [s.strip(" *") for s in line.strip("|").split("|")]
        if len(cells) > 1 and keyname(cells[0]) in ("day", "date"):
            headings = cells
            continue
        if headings and len(headings) == len(cells) and extract_day(cells[0]):
            yield dict(zip(headings, cells))
            continue
        day = extract_day(line) if len(DAY.findall(line)) == 1 else None
        match = re.match(r"^\s*\d+[.)]\s*(.+?)\s*[-–—|]\s*20\d\d", line)
        if day and (not sport or match) and not line.lower().startswith("main sleep window"):
            if current:
                yield current
            current = {"date": day}
            if match:
                current["sport"] = match[1]
            line = DAY.sub("", line, count=1).lstrip(" :|–—-")
            line = re.sub(r"^\([A-Za-z]+\)\s*[:|–—-]?\s*", "", line)
            if not sport and title and re.fullmatch(r"[+-]?\d[\d.,]*\s*%?", line):
                current[title] = line
                continue
        group = None
        for cell in re.split(r"\s*[|;]\s*|,\s+(?=[A-Za-z])", line):
            kv = re.match(r"^\s*[-*]*\s*([^:=]+?)\s*[:=]\s*(.+?)\s*$", cell)
            if kv:
                label, value = kv[1].strip(" *"), kv[2].strip(" *")
                group = None
                if q := QUALIFIED.match(value):
                    group, label, value = label, f"{label} {q[1]}", q[2]
                current[label] = value
            elif group and (q := QUALIFIED.match(cell.strip())):
                current[f"{group} {q[1]}"] = q[2]
            elif not sport and current.get("date") and (pair := LABELLED.match(cell.strip())):
                current.setdefault(pair[1], pair[2])
    if current:
        yield current


def records(result, sport=False):
    def unpack(data):
        if isinstance(data, str):
            if data.lstrip().startswith(("{", "[", '"')):  # COROS can JSON-encode its text replies
                try:
                    yield from unpack(json.loads(data))
                    return
                except json.JSONDecodeError:
                    pass
            yield from fields_from_text(data, sport)
        elif isinstance(data, list):
            for value in data:
                yield from unpack(value)
        elif isinstance(data, dict):
            if any(keyname(k) in ("date", "day", "happenday", "startdate", "wakedate") for k in data):
                out = {}
                for k, v in data.items():
                    if isinstance(v, dict):
                        out.update(v)
                    elif not isinstance(v, list):
                        out[k] = v
                yield out
            else:
                for k, v in data.items():
                    if isinstance(v, dict) and DAY.fullmatch(k):
                        yield {"date": k, **v}
                    elif isinstance(v, (list, dict)):
                        yield from unpack(v)
    if result.get("structuredContent"):
        structured = list(unpack(result["structuredContent"]))
        if structured:
            yield from structured
            return
    for content in result.get("content", []):
        if content.get("type") == "text":
            yield from unpack(content.get("text", ""))


def normalize(name, result, days, activities, zone=None):
    count = 0
    for row in records(result, name == "querySportRecords"):
        values = {keyname(k): v for k, v in row.items()}
        day = next((extract_day(values[k]) for k in ("date", "day", "happenday", "startdate", "wakedate")
                    if k in values), None)
        if not day:
            continue
        if name == "querySportRecords":
            sport = values.get("sport") or values.get("sportname") or values.get("sporttype")
            minutes = duration(values.get("durationminutes", values.get("duration", values.get("workouttime", ""))))
            if not sport or not minutes:
                continue
            a = {"sport": str(sport), "duration": minutes}
            if "distancekm" in values or "km" in str(values.get("distance", "")).lower():
                a["distance"] = scalar(values.get("distancekm", values.get("distance")))
            if values.get("starttime"):
                t = re.search(r"\b\d{1,2}:\d{2}(?::\d{2})?", str(values["starttime"]))
                if t:
                    a["time"] = t[0].zfill(5 if t[0].count(":") == 1 else 8)
            elif zone and (stamp := values.get("starttimestamp") or
                           re.search(r"startTimestamp=(\d+)", " ".join(map(str, values.values())))):
                stamp = stamp[1] if isinstance(stamp, re.Match) else stamp
                a["time"] = datetime.fromtimestamp(int(stamp), zone).strftime("%H:%M:%S")
            if isinstance(values.get("location"), str) and values["location"].strip():
                a["title"] = values["location"].strip()[:200]
            for k, key in (("averageheartrate", "avg_hr"), ("avghr", "avg_hr"), ("calories", "kcal")):
                if k in values:
                    a[key] = scalar(values[k])
            if values.get("labelid"):
                a["coros_id"] = str(values["labelid"])
            activities.append((day, a, str(values["labelid"]) if values.get("labelid") else None))
            count += 1
            continue
        metrics = {}
        for label, value in values.items():
            key = FIELD.get(label)
            if not key:
                continue
            if name == "queryHealthCheckTimeSeries" and key not in ("respiration", "spo2"):
                continue
            v = duration(value) if key in ("sleep", "awake", "deep", "light", "rem", "exercise") else scalar(value)
            if v is not None and DAILY[key][0] <= v <= DAILY[key][1]:
                metrics[key] = v
        if metrics.get("sleep") is not None:
            for k, label in (("deep", "deepsleepratio"), ("light", "lightsleepratio"), ("rem", "remratio")):
                if "%" in str(values.get(label)) and scalar(values[label]) is not None:
                    metrics[k] = round(metrics["sleep"] * scalar(values[label]) / 100, 1)
        padding = metrics.keys() <= {"steps", "kcal", "exercise"} and not any(metrics.values())
        if metrics and not padding:  # COROS pads days the watch wasn't worn with zero steps/calories/exercise
            days[day].update(metrics)
            count += 1
    return count


def fetch_sleep(client, first, last, zone, days, raw, run):
    pulses = {}
    while first <= last:
        stop = min(first + timedelta(days=6), last)
        window = {"startDate": first.strftime("%Y%m%d"), "endDate": stop.strftime("%Y%m%d")}
        stages = client.call("querySleepStages", window)
        raw.append({"tool": "querySleepStages", "arguments": window, "result": stages})
        spans = sorted(overnight.coros_stages(stages, zone))
        if not spans:
            run.warn("No timestamped COROS sleep stages found; no overnight minimum inferred.")
        sessions = []
        end_at = 0
        for a, b, stage in spans:
            if not sessions or a > end_at + 3 * 3600:
                sessions.append([])
            sessions[-1].append((a, b, stage))
            end_at = max(end_at, b)
        for session in sessions:
            wake = datetime.fromtimestamp(max(v[1] for v in session), zone).date()
            if not first <= wake <= stop:
                continue
            dates = {datetime.fromtimestamp(a, zone).date() for a, _, _ in session} | {wake}
            for day in sorted(dates):
                if day not in pulses:
                    args = {"startDate": day.strftime("%Y%m%d")}
                    response = client.call("queryHeartRateTimeSeries", args)
                    raw.append({"tool": "queryHeartRateTimeSeries", "arguments": args, "result": response})
                    pulses[day] = list(overnight.coros_pulse(response, day, zone))
            low = overnight.asleep_minimum(session, (p for d in dates for p in pulses[d]))
            if low is not None:
                target = days[wake.isoformat()]
                target["sleep_hr_min"] = min(low, target.get("sleep_hr_min", low))
            else:
                run.warn(f"{wake}: no overlapping sleeping pulse readings.")
        first = stop + timedelta(days=1)


def poll(db, key, start, end):
    first, last = date.fromisoformat(valid_day(start)), date.fromisoformat(valid_day(end))
    profile = store.get(db, "profile")
    current = date.fromisoformat(today(profile))
    zone = ZoneInfo(profile["timezone"])
    if not 0 <= (last - first).days < 31 or last > current:
        raise Problem("Choose up to 31 days ending no later than today.")
    with store.tracked(db, "COROS") as run:
        run.notes.append(f"{start} to {end}.")
        client = Client(db, key)
        catalog = client.catalog()
        days, activities, raw = defaultdict(dict), [], []
        while first <= last:
            stop = min(first + timedelta(days=6), last)
            for name, args in requests_for(catalog, first, stop, current):
                try:
                    result = client.call(name, args)
                except Problem as exc:
                    run.warn(f"{name}: {exc}")
                    if "HTTP 429" in str(exc) or "HTTP 401" in str(exc):
                        first = last
                        break
                    continue
                raw.append({"tool": name, "arguments": args, "result": result})
                try:
                    matched = normalize(name, result, days, activities, zone)
                except (ValueError, TypeError, OverflowError, OSError, Problem):
                    matched = 0
                if not matched:
                    content = str(result.get("content", ""))
                    # EvoLab weeks can hold only rolling load figures, which are deliberately not imported
                    if not re.search(r"\bno\b|\b0 records\b|not available|\bload 6-week\b", content, re.I):
                        run.warn(f"{name}: no mapped fields; inspect raw data.")
            first = stop + timedelta(days=1)
        if profile.get("sleep_samples") and not any("HTTP 429" in note or "HTTP 401" in note for note in run.notes):
            try:
                fetch_sleep(client, date.fromisoformat(start), last, zone, days, raw, run)
            except Problem as exc:
                run.warn(f"Sleep sample import: {exc}")
        if not raw:
            raise Problem(" ".join(run.notes) or "No COROS reply.", 502)
        run.file = store.archive(db, f"coros-{start}-{end}.json", io.BytesIO(store.encoded(raw).encode()), "COROS")
        for day, data, uid in ([(k, v, None) for k, v in days.items()] + activities):
            if not start <= day <= end:
                run.warn("Out-of-period results kept in the original reply only.")
                continue
            try:
                run.add("activity" if "sport" in data else "daily", day, "COROS", data, uid)
            except Problem as exc:
                run.warn(f"{day}: {exc}")
        if not sum(run.counts.values()):
            run.warn("No measurements imported. Check the COROS app and the original response.")
    return run.id


HISTORY_EMPTY_MONTHS = 3  # older than this many consecutive empty months is treated as the start of the account
HISTORY_RETRY = timedelta(minutes=30)


def start_history(db, before):
    """Queue a month-by-month import of everything COROS holds before `before` (ISO date)."""
    end = date.fromisoformat(before) - timedelta(days=1)
    store.put(db, "coros_history", {"end": end.isoformat(), "empty": 0, "done": False, "wait": None})


def history_due(db):
    state = store.get(db, "coros_history")
    return bool(state and not state["done"] and (not state["wait"] or state["wait"] <= datetime.now(UTC).isoformat()))


def history_step(db, key):
    """Import the next older month of COROS history. Returns the (start, end) polled, or None."""
    if not history_due(db):
        return None
    state = store.get(db, "coros_history")
    end = date.fromisoformat(state["end"])
    start = end - timedelta(days=30)
    try:
        run_id = poll(db, key, start.isoformat(), end.isoformat())
    except Problem:
        run_id = None
    row = run_id and db.execute("SELECT added+changed+unchanged, detail FROM runs WHERE id=?", (run_id,)).fetchone()
    if not row or "HTTP 429" in row[1] or "HTTP 401" in row[1]:
        state["wait"] = (datetime.now(UTC) + HISTORY_RETRY).isoformat(timespec="seconds")
    else:
        state["empty"] = 0 if row[0] else state["empty"] + 1
        state["end"] = (start - timedelta(days=1)).isoformat()
        state["done"] = state["empty"] >= HISTORY_EMPTY_MONTHS
        state["wait"] = None
    with db:
        store.put(db, "coros_history", state)
    return start.isoformat(), end.isoformat()


def fetch_missing_files(db, key, start, end):
    # Reserve at most 4 x 5 files per rolling day for this opt-in job; other clients share COROS's quota.
    since = (datetime.now(UTC) - timedelta(days=1)).isoformat(timespec="seconds")
    requested = [r[0] for r in db.execute("SELECT source FROM runs WHERE source LIKE 'COROS FIT %' AND started>=?", (since,))]
    if len(requested) >= 4:
        return
    summaries, files = defaultdict(list), defaultdict(list)
    for row in db.execute("SELECT * FROM entries WHERE kind='activity' AND day BETWEEN ? AND ?", (start, end)):
        a = store.item(row)
        if a["source"] == "COROS" and insights.sport_key(a["sport"]) in ("run", "ride"):
            summaries[a["day"]].append(a)
        elif a.get("gap_mps") or a.get("power20") or a["source"] == "FIT":
            files[a["day"]].append(a)
    for day in sorted(summaries, reverse=True):
        label = "COROS FIT " + day
        if label in requested or all(any(insights.same_session(a, b) for b in files[day]) for a in summaries[day]):
            continue
        stamp = day.replace("-", "")
        extra(db, key, "downloadActivityFitFiles", {"startDate": stamp, "endDate": stamp, "limit": 5}, label)
        requested.append(label)
        if len(requested) >= 4:
            break


def extra(db, key, name, args, label=None):
    if name not in EXTRAS or not isinstance(args, dict):
        raise Problem("Choose a supported read tool and JSON arguments.")
    with store.tracked(db, label or f"COROS: {name}") as run:
        result = Client(db, key).call(name, args)
        raw = {"tool": name, "arguments": args, "result": result}
        run.file = store.archive(db, f"{name}.json", io.BytesIO(store.encoded(raw).encode()), "COROS")
        if name == "downloadActivityFitFiles":
            for part in result.get("content", []):
                blob = part.get("resource", {}).get("blob") or part.get("data")
                if blob:
                    try:
                        fit = io.BytesIO(base64.b64decode(blob, validate=True))
                        ingest.read_fit(run, fit, ZoneInfo(store.get(db, "profile")["timezone"]),
                                        coros_id=args.get("labelId"))
                    except (*ingest.BAD_FORMAT, Problem):
                        run.warn("Could not decode one FIT attachment. Check the raw response.")
            if not sum(run.counts.values()):
                run.warn("No readable embedded FIT files. Try Training Hub export.")
        else:
            run.notes.append("Original tool reply saved for download, not included in daily scores.")
    return run.file


# --- Per-activity detail, fetched when an activity is opened and cached locally -------------------------

def reply_text(result):
    parts = []
    for content in result.get("content", []):
        if content.get("type") == "text":
            value = content.get("text", "")
            while isinstance(value, str) and value.lstrip().startswith('"'):
                try:
                    value = json.loads(value)
                except json.JSONDecodeError:
                    break
            parts.append(value if isinstance(value, str) else json.dumps(value))
    return "\n".join(parts)


def reply_json(result):
    value = reply_text(result).strip()
    for _ in range(3):
        if not isinstance(value, str):
            return value
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return None
    return value if not isinstance(value, str) else None


def label_lines(text):
    """'Label: value' lines, skipping titles and rules."""
    out = []
    for line in text.splitlines():
        m = re.match(r"^\s*([A-Za-z][^:]{1,40}):\s+(.+?)\s*$", line)
        if m and not line.lstrip().startswith(("=", "-")):
            out.append([m[1].strip(), m[2]])
    return out


def find_record(text, label):
    """The querySportRecords block for one labelId: sport type, location, start time."""
    for block in re.split(r"\n\s*\n|\n(?=\d+\. )", text):
        if f"LabelId: {label}" in block:
            sport = re.search(r"SportType:\s*(\d+)", block)
            place = re.search(r"Location:\s*(.+)", block)
            start = re.search(r"startTimestamp=(\d+)", block)
            return {"sport_type": int(sport[1]) if sport else None, "location": place[1].strip() if place else None,
                    "start": int(start[1]) if start else None}
    return {}


LAP_KEYS = {  # COROS lap column → (our key, divisor). Distances in cm, vertical oscillation in mm, vertical ratio ‰.
    "distance": ("distance", 100), "time": ("seconds", 1), "avgPace": ("pace", 1), "adjustedPace": ("adjusted_pace", 1),
    "avgHr": ("avg_hr", 1), "maxHr": ("max_hr", 1), "avgCadence": ("cadence", 1), "maxCadence": ("max_cadence", 1),
    "avgPower": ("power", 1), "avgStrideLength": ("stride", 100), "groundTime": ("ground_contact", 1),
    "strideHeight": ("vertical_oscillation", 10), "strideRatio": ("vertical_ratio", 10), "elevGain": ("ascent", 1),
    "totalDescent": ("descent", 1), "formPower": ("form_power", 1), "legStiffness": ("stiffness", 1),
}


def coros_laps(data):
    groups = [g for g in (data or {}).get("lapGroups", []) if isinstance(g, dict) and g.get("type") != -1 and g.get("laps")]
    laps = []
    for lap in (groups[0]["laps"] if groups else [])[:500]:
        row = {}
        for name, (key, scale) in LAP_KEYS.items():
            v = lap.get(name)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                row[key] = v / scale
        side = left_share(lap.get("groundBalance"))  # Only a pod worn at the waist measures each foot.
        if side:
            row["balance"] = side
        if row:
            laps.append(row)
    return laps


def coros_entry(db, uid):
    """The COROS summary row behind an activity, or the COROS row matching an imported file of the same session."""
    row = store.find(db, uid)
    a = store.item(row, private=True)
    if a["kind"] != "activity":
        raise Problem("Only activities have COROS detail.")
    if a["source"] != "COROS":
        same = [store.item(r, private=True) for r in
                db.execute("SELECT * FROM entries WHERE kind='activity' AND source='COROS' AND day=?", (a["day"],))]
        a = next((b for b in same if insights.same_session(a, b)), None)
    if not a or not str(a.get("external") or "").isdigit():
        return None
    return a


def activity_detail(db, key, a, refresh=False):
    label = a["external"]
    cache = f"coros_activity:{label}"
    cached = store.get(db, cache)
    if cached and not refresh:
        return cached
    client = Client(db, key)
    stamp = a["day"].replace("-", "")
    found = find_record(reply_text(client.call("querySportRecords", {"startDate": stamp, "endDate": stamp, "limit": 50})),
                        label)
    sport = found.get("sport_type") or (cached or {}).get("sport_type")
    if not sport:
        raise Problem("COROS no longer lists this activity.", 404)
    out = {"label": label, "sport_type": sport, "location": found.get("location"), "start": found.get("start"),
           "fetched": datetime.now(UTC).isoformat(timespec="seconds"), "errors": []}
    args = {"labelId": label, "sportType": sport}
    for name in ("queryActivitySummary", "queryActivityLapData", "queryActivityDetail"):
        try:
            result = client.call(name, args)
        except Problem as e:
            out["errors"].append(f"{name}: {e}")
            continue
        if name == "queryActivitySummary":
            out["summary"] = label_lines(reply_text(result))
        elif name == "queryActivityLapData":
            out["laps"] = coros_laps(reply_json(result))
        else:
            text = reply_text(result)
            out["info"] = [[k, v] for k, v in label_lines(text) if not k.startswith("Seconds")]
            curve = re.search(r"Seconds\s+\d+\D+\d+\s*\(bpm\):\s*([\d\s]+)", text)
            if curve:
                out["recovery"] = [int(v) for v in curve[1].split()][:3600]
    store.put(db, cache, out)
    db.commit()
    return out


def activity_fit(db, key, a):
    """Export one activity's original FIT file (GPS and per-second records). Uses one file of COROS's daily quota."""
    since = (datetime.now(UTC) - timedelta(days=1)).isoformat(timespec="seconds")
    recent = db.execute("SELECT count(*) FROM runs WHERE source LIKE 'COROS FIT%' AND started>=?", (since,)).fetchone()[0]
    if recent >= 40:
        raise Problem("Today's COROS file export allowance is nearly used. Try again tomorrow.", 429)
    detail = activity_detail(db, key, a)
    return extra(db, key, "downloadActivityFitFiles", {"labelId": a["external"], "sportType": detail["sport_type"]},
                 f"COROS FIT {a['day']} {a['sport']}"[:100])
