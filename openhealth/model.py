"""The same record contract is used by the UI, file importers and personal API."""

import math
from datetime import date, datetime, time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class Problem(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def text(value, label, limit=120, required=True):
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise Problem(f"{label} must be text between {int(required)} and {limit} characters.")
    return value.strip()


def number(value, label, low, high):
    try:
        if isinstance(value, bool):
            raise ValueError
        n = float(value)
        if math.isfinite(n) and low <= n <= high:
            return int(n) if n.is_integer() else round(n, 6)
    except (TypeError, ValueError, OverflowError):
        pass
    raise Problem(f"{label} must be a number between {low} and {high}.")


def left_share(value):
    """Left/right balance as the percent of ground time spent on the left foot, or None when it is not a balance.
    Devices write it as percent, tenths or hundredths of a percent."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    for scale in (1, 10, 100):
        if 30 <= value / scale <= 70:
            return round(value / scale, 2)
    return None


def integer(value, label, low, high):
    n = number(value, label, low, high)
    if not isinstance(n, int):
        raise Problem(f"{label} must be a whole number.")
    return n


def valid_day(value):
    try:
        if isinstance(value, str) and len(value) == 10 and date.fromisoformat(value).isoformat() == value:
            if "1900-01-01" <= value <= "2200-12-31":
                return value
    except ValueError:
        pass
    raise Problem("Expected a calendar date (YYYY-MM-DD).")


def today(profile):
    return datetime.now(ZoneInfo(profile["timezone"])).date().isoformat()


SOURCE_CATEGORIES = ("sleep", "hrv_rhr", "steps", "body", "activity")
RUNNER = {"model": "auto", "discipline": "all", "ctl": 42, "atl": 7, "rest": 55, "threshold_hr": 170,
          "threshold_pace": 480, "run_ftp": None, "bike_ftp": None, "target": 150, "baseline": 86,
          "metric": "pace", "include_treadmill": False, "show_excluded": False}
PALETTES = {
    "trailhead": "Trailhead", "night-swim": "Night Swim", "honeycomb": "Honeycomb", "violet-dusk": "Violet Dusk",
    "sea-glass": "Sea Glass", "ember-clay": "Ember Clay", "glacier": "Glacier", "wild-rose": "Wild Rose",
    "moon-slate": "Moon Slate", "fern-grove": "Fern Grove", "cobalt-run": "Cobalt Run", "neon-pulse": "Neon Pulse",
}
DEFAULTS = {"name": "", "timezone": "UTC", "birth_date": "", "sleep_goal": 480, "step_goal": 10000, "kcal_goal": 1000,
            "units": "us", "focus": "", "sync_minutes": 30, "runner": RUNNER, "auto_fit": False,
            "sleep_samples": False, "theme": "system", "palette": "trailhead", "overview_prompt": "",
            "source_priority": [], "source_preferences": {}}


def source_priority_setting(values):
    if values is None:
        return []
    if not isinstance(values, list) or len(values) > 20:
        raise Problem("Source priority must be a list of at most 20 source names.")
    out = []
    for item in values:
        name = text(item, "Source name", 70)
        if name not in out:
            out.append(name)
    return out


def source_preferences_setting(values):
    if values is None:
        return {}
    if not isinstance(values, dict) or set(values) - set(SOURCE_CATEGORIES):
        raise Problem("Unknown source preference category.")
    out = {}
    for k, v in values.items():
        if v not in (None, ""):
            out[k] = text(v, f"Preferred source for {k}", 70)
    return out


def runner_settings(values):
    if not isinstance(values, dict):
        raise Problem("Invalid running options.")
    cfg = RUNNER | {k: values[k] for k in RUNNER.keys() & values.keys()}
    for k, bounds in {"ctl": (2, 365), "atl": (1, 180), "rest": (20, 130), "threshold_hr": (80, 230),
                      "threshold_pace": (180, 1800), "target": (135, 175), "baseline": (0, 130)}.items():
        cfg[k] = integer(cfg[k], k, *bounds)
    for k in ("run_ftp", "bike_ftp"):
        cfg[k] = None if cfg[k] in ("", None) else number(cfg[k], k, 1, 3000)
    if cfg["ctl"] <= cfg["atl"] or cfg["threshold_hr"] <= cfg["rest"] or cfg["target"] % 5:
        raise Problem("Use CTL > ATL, threshold HR > resting HR and target HR in steps of 5.")
    if cfg["model"] not in ("auto", "power", "hr", "pace", "rpe") or cfg["discipline"] not in ("all", "run", "bike"):
        raise Problem("Unknown load model or sport.")
    if cfg["metric"] not in ("pace", "beats", "efficiency") or any(
            type(cfg[k]) is not bool for k in ("include_treadmill", "show_excluded")):
        raise Problem("Invalid report controls.")
    return cfg


def profile(data):
    if not isinstance(data, dict):
        raise Problem("Expected profile settings.")
    p = DEFAULTS | data
    try:
        p["timezone"] = text(p["timezone"], "Time zone")
        ZoneInfo(p["timezone"])
    except (ValueError, ZoneInfoNotFoundError):
        raise Problem("Use a time zone name such as America/Los_Angeles.") from None
    if p["units"] not in ("metric", "us"):
        raise Problem("Choose metric or imperial units.")
    if type(p["sync_minutes"]) is not int or p["sync_minutes"] not in (0, 15, 30, 60, 180):
        raise Problem("Invalid sync frequency.")
    if p["theme"] not in ("light", "dark", "system"):
        raise Problem("Choose light, dark or device appearance.")
    if not isinstance(p["palette"], str) or p["palette"] not in PALETTES:
        raise Problem("Choose a color theme from Settings.")
    if any(type(p[k]) is not bool for k in ("auto_fit", "sleep_samples")):
        raise Problem("Automatic FIT and sleep sample downloads must be on or off.")
    birth = p["birth_date"]
    if birth != "" and valid_day(birth) >= today(p):
        raise Problem("Birth date must be in the past.")
    return {"name": text(p["name"], "Name", 45), "timezone": p["timezone"],
            "birth_date": birth, "runner": runner_settings(p["runner"]),
            "auto_fit": p["auto_fit"], "sleep_samples": p["sleep_samples"], "theme": p["theme"], "palette": p["palette"],
            "sleep_goal": integer(p["sleep_goal"], "Sleep goal in minutes", 180, 840),
            "step_goal": integer(p["step_goal"], "Daily step goal", 100, 200000),
            "kcal_goal": integer(p["kcal_goal"], "Daily calorie goal", 50, 20000),
            "units": p["units"], "focus": text(p["focus"], "Goal", 500, False),
            "overview_prompt": text(p["overview_prompt"], "Overview system prompt", 8000, False),
            "sync_minutes": p["sync_minutes"],
            "source_priority": source_priority_setting(p.get("source_priority")),
            "source_preferences": source_preferences_setting(p.get("source_preferences"))}


DAILY = {
    "steps": (0, 500000), "hrv": (0.01, 1500), "rhr": (1, 300), "hr": (1, 300),
    "sleep_hr_min": (1, 300),
    "sleep": (0, 1440), "deep": (0, 1440), "rem": (0, 1440), "light": (0, 1440),
    "awake": (0, 1440), "sleep_score": (0, 100), "recovery": (0, 100),
    "stress": (0, 100), "spo2": (1, 100), "respiration": (0.1, 150),
    "weight": (0.1, 1000), "vo2": (1, 200), "kcal": (0, 50000),
    "distance": (0, 5000), "exercise": (0, 1440), "glucose": (1, 2000), "load": (0, 10000),
}
ACTIVITY = {
    "duration": (0.001, 100000), "distance": (0, 20000), "avg_hr": (1, 300),
    "max_hr": (1, 300), "effort": (1, 10), "elevation": (0, 100000),
    "cadence": (1, 500), "power": (0, 10000), "kcal": (0, 200000), "load": (0, 10000),
    "steady_min": (0, 100000), "raw_mps": (.001, 30), "gap_mps": (.001, 60), "steady_hr": (1, 300),
    "speed_cv": (0, 100), "drift_pct": (-10000, 100), "weighted_power": (0, 10000), "power20": (0, 10000),
    "elapsed_seconds": (0.01, 1e7),
}
BEST_DISTANCES = (400, 800, 1000, 1609.344, 3000, 5000, 10000, 21097.5, 42195)
RACE_DISTANCES = (5, 10, 21.0975, 42.195)
# A lap's running form is in the units a lap table shows: stride m, vertical oscillation cm, ground contact ms.
LAP_FIELDS = ("start", "seconds", "distance", "avg_hr", "max_hr", "speed", "max_speed", "cadence", "power",
              "ascent", "descent", "stride", "ground_contact", "vertical_oscillation", "vertical_ratio", "balance")
# Extra FIT session values: speeds m/s, temperatures °C, lengths mm, times ms, balance % of ground time on the left foot.
STAT_FIELDS = {"avg_speed", "max_speed", "descent", "max_power", "normalized_power", "tss", "aerobic_te",
               "anaerobic_te", "avg_temp", "max_temp", "max_cadence", "vertical_oscillation", "ground_contact",
               "step_length", "vertical_ratio", "balance", "strides", "elapsed", "moving"}
TRACE_SIZES = (5, 9, 14)  # Route only; with distance, speed, power and cadence; with temperature and running form.
RUN_FIELDS = {"run_type", "steady", "outlier", "race", "drift_steady", "drift_race", "gap_basis", "estimated_duration"}
PANEL = {
    "age": ("Age at draw", "years", 20, 85), "albumin": ("Albumin", "g/L", 1, 100),
    "creatinine": ("Creatinine", "umol/L", 1, 5000), "glucose": ("Glucose", "mmol/L", 0.1, 100),
    "crp": ("C-reactive protein", "mg/dL", 0.0001, 100),
    "lymph": ("Lymphocytes", "%", 0, 100), "mcv": ("Mean cell volume", "fL", 1, 200),
    "rdw": ("RDW-CV", "%", 1, 80), "alp": ("Alkaline phosphatase", "U/L", 1, 10000),
    "wbc": ("White blood cells", "10^9/L", 0.01, 1000),
}
SCALARS = {
    "daily": DAILY, "activity": ACTIVITY, "journal": {"mood": (1, 5)},
    "panel": {k: v[2:] for k, v in PANEL.items()},
    "lab": {k: (-1e10, 1e10) for k in ("value", "low", "high")},
    "scheduled": {"duration": ACTIVITY["duration"]}, "routine": {},
    "record": {}, "memory": {}, "chat": {}, "event": {}, "custom_chart": {}, "run_week": {"miles": (0, 5000)},
    "race_result": {"distance": (5, 42.195), "seconds": (300, 86400), "coros": (300, 86400), "strava": (300, 86400)},
}
STRINGS = {
    "daily": (), "activity": ("title", "sport", "note", "coros_id", "provider_id"), "journal": ("note",),
    "lab": ("title", "unit", "note", "loinc"),
    "panel": ("note",), "record": ("title", "note"), "memory": ("title", "note"),
    "scheduled": ("title", "sport", "note", "plan"), "routine": ("title", "sport", "note"),
    "chat": ("question", "answer", "mode", "conversation", "title"), "event": ("title", "category", "note"),
    "custom_chart": ("title",), "run_week": (), "race_result": ("title",),
}
REQUIRED = {
    "activity": ("sport", "duration"), "lab": ("title", "value", "unit"),
    "panel": tuple(PANEL), "record": ("title",), "memory": ("title", "note"),
    "scheduled": ("title", "sport", "duration"), "routine": ("title", "sport", "blocks"),
    "chat": ("question", "answer"), "event": ("title", "category"), "run_week": ("miles",),
    "custom_chart": ("title", "series"), "race_result": ("distance", "seconds"),
}

# Older versions also stored meals and more journal fields. Those rows stay in the database and in backups;
# they are left out when the dashboard is built and skipped by a restore.
RETIRED = ("meal",)


def retired(row):
    return row["kind"] in RETIRED or (row["kind"] == "journal" and "mood" not in row and not row.get("note"))


def block(data):
    if not isinstance(data, dict):
        raise Problem("Each workout step needs a label and duration or sets.")
    row = {"label": text(data.get("label"), "Step", 160)}
    if "sets" in data:
        row.update(sets=integer(data["sets"], "Sets", 1, 100),
                   reps=integer(data.get("reps"), "Reps", 1, 1000),
                   kg=number(data.get("kg", 0), "Weight (kg)", 0, 2000))
    else:
        row["minutes"] = number(data.get("minutes"), "Step duration", 0.01, 1440)
    return row


def coach_refs(values):
    if not isinstance(values, list) or len(values) > 12:
        raise Problem("Choose up to 12 records or days.")
    refs = []
    for value in values:
        prefix, _, key = text(value, "Reference", 128).partition(":")
        if prefix == "day":
            valid_day(key)
        elif prefix not in ("entry", "source") or not key:
            raise Problem("Choose a record or day from the @ menu.")
        ref = f"{prefix}:{key}"
        if ref not in refs:
            refs.append(ref)
    return refs


def clean(kind, data):
    if not isinstance(kind, str) or kind not in SCALARS or not isinstance(data, dict):
        raise Problem("Unknown record type.")
    out = {}
    for key, bounds in SCALARS[kind].items():
        if data.get(key) not in (None, ""):
            out[key] = number(data[key], key, *bounds)
    for key in STRINGS[kind]:
        if data.get(key) not in (None, ""):
            if kind == "memory" and key == "note":
                # Preserve Markdown whitespace and combined legacy notes. Interactive edits are bounded separately.
                if not isinstance(data[key], str) or not data[key].strip():
                    raise Problem("Expected Markdown notes.")
                out[key] = data[key]
                continue
            limit = {"note": 32000, "question": 2000, "answer": 16000, "title": 200}
            out[key] = text(data[key], key, limit.get(key, 120))
    if kind == "memory" and "origins" in data:
        origins = data["origins"]
        if not isinstance(origins, dict) or not all(isinstance(ids, list) for ids in origins.values()):
            raise Problem("Invalid Coach memory sources.")
        out["origins"] = {text(line, "Memory line", 520): [text(uid, "Conversation") for uid in ids]
                          for line, ids in origins.items()}
    if kind == "chat":
        out["refs"] = coach_refs(data.get("refs", []))
        for key in ("from", "to"):
            if data.get(key):
                out[key] = valid_day(data[key])
        for key in ("pinned", "memory", "private"):
            if type(data.get(key, False)) is not bool:
                raise Problem(f"{key} must be a boolean.")
            out[key] = data.get(key, False)
    if kind in ("activity", "scheduled") and data.get("time"):
        try:
            out["time"] = time.fromisoformat(data["time"]).replace(tzinfo=None).isoformat(timespec="seconds")
        except (ValueError, TypeError):
            raise Problem("Time must be HH:MM or HH:MM:SS.") from None
    if kind in ("routine", "scheduled", "activity") and "blocks" in data:
        if not isinstance(data["blocks"], list) or not 1 <= len(data["blocks"]) <= 100:
            raise Problem("Include 1 to 100 workout steps.")
        out["blocks"] = [block(r) for r in data["blocks"]]
    if kind == "scheduled":
        for key in ("done", "paused"):
            if type(data.get(key, False)) is not bool:
                raise Problem(f"{key} must be a boolean.")
            out[key] = data.get(key, False)
    if kind == "lab" and out.get("low", -math.inf) > out.get("high", math.inf):
        raise Problem("The reference range is reversed.")
    if kind == "daily" and "steps" in out:
        out["steps"] = integer(out["steps"], "Steps", *DAILY["steps"])
    if kind == "daily" and "step_hours" in data:
        bins = data["step_hours"]
        if not isinstance(bins, list) or len(bins) != 24 or not any(v is not None for v in bins):
            raise Problem("step_hours needs 24 hourly counts. Use null for unrecorded hours.")
        bins = [None if v is None else integer(v, "Hourly steps", 0, 500000) for v in bins]
        total = integer(sum(v or 0 for v in bins), "Daily step total", *DAILY["steps"])
        if out.get("steps", total) != total:
            raise Problem("Daily steps must equal the sum of the supplied hourly steps.")
        out.update(steps=total, step_hours=bins)
    if kind == "race_result":
        if out.get("distance") not in RACE_DISTANCES:
            raise Problem("Select a supported race distance.")
        for k in ("seconds", "coros", "strava"):
            if k in out and not 2 <= out[k] / (out["distance"] * 60) <= 20:
                raise Problem("Check your finish times and the selected race distance.")
    if kind == "event" and out.get("category") not in ("Race", "Illness", "Other"):
        raise Problem("Choose Race, Illness or Other.")
    if kind == "custom_chart":
        series = data.get("series")
        if not isinstance(series, list) or not 1 <= len(series) <= 4:
            raise Problem("Choose one to four chart metrics.")
        out["series"] = [text(k, "Metric", 90) for k in series]
    if kind == "activity":
        if "best_efforts" in data:
            efforts = data["best_efforts"]
            if not isinstance(efforts, dict) or set(efforts) - {str(m) for m in BEST_DISTANCES}:
                raise Problem("Expected best efforts keyed by supported distances in meters.")
            out["best_efforts"] = {m: number(v, "Best effort seconds", .01, 1e7) for m, v in efforts.items()}
        for key in RUN_FIELDS & data.keys():
            v = data[key]
            if key == "run_type":
                if v not in ("road", "trail", "treadmill"):
                    raise Problem("Run type must be road, trail or treadmill.")
            elif key == "gap_basis":
                v = text(v, "GAP source", 60)
            elif type(v) is not bool:
                if str(v).lower() not in ("true", "false", "1", "0"):
                    raise Problem(f"Invalid {key} flag.")
                v = str(v).lower() in ("true", "1")
            out[key] = v
        if out.get("run_type") == "treadmill" and "raw_mps" in out:
            out["gap_mps"] = out["raw_mps"]
    if kind == "activity" and "trace" in data:
        points = data["trace"]
        if not isinstance(points, list) or len(points) > 1000:
            raise Problem("Expected at most 1,000 preview samples.")
        out["trace"] = []
        # [seconds, hr, altitude, lat, lon], then [distance, speed, power, cadence], then [temperature °C,
        # ground contact ms, vertical oscillation mm, vertical ratio %, balance % left].
        for point in points:
            if not isinstance(point, list) or len(point) not in TRACE_SIZES:
                raise Problem("Invalid activity sample.")
            out["trace"].append([None if v is None else number(v, "Sample", -1e8, 1e8) for v in point])
    if kind == "activity" and "laps" in data:
        laps = data["laps"]
        if not isinstance(laps, list) or len(laps) > 500 or not all(isinstance(lap, dict) for lap in laps):
            raise Problem("Expected at most 500 laps.")
        out["laps"] = [{k: number(lap[k], "Lap value", -1e8, 1e8) for k in LAP_FIELDS if lap.get(k) is not None}
                       for lap in laps]
    if kind == "activity" and "stats" in data:
        stats = data["stats"]
        if not isinstance(stats, dict) or set(stats) - STAT_FIELDS:
            raise Problem("Unknown activity statistic.")
        out["stats"] = {k: number(v, "Activity statistic", -1e8, 1e8) for k, v in stats.items() if v is not None}
    for name in REQUIRED.get(kind, ()):
        if name not in out:
            raise Problem(f"Missing {name} for {kind}.")
    if not out:
        raise Problem(f"No recognized {kind} fields.")
    return out
