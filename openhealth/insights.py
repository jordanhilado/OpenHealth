"""Transparent estimates for personal tracking, not clinical recommendations."""

import math
import re
from collections import defaultdict
from datetime import date, timedelta
from statistics import fmean, median, stdev

from .model import DAILY, PANEL, Problem, integer, retired, text, valid_day


def pheno_age(p):
    # Clinical PhenoAge (Levine 2018, BioAge original coefficients). Evaluate the
    # compound log of survival in log space to avoid cancellation at either extreme.
    linear = (-19.90667 - .03359355 * p["albumin"] + .009506491 * p["creatinine"]
              + .1953192 * p["glucose"] + .09536762 * math.log(p["crp"]) - .01199984 * p["lymph"]
              + .02676401 * p["mcv"] + .3306156 * p["rdw"] + .001868778 * p["alp"]
              + .05542406 * p["wbc"] + .08035356 * p["age"])
    return round(141.50225 + (linear + math.log(.0055305 * 1.51714 / .007692696)) / .090165, 1)


def age_on(birth, end):
    return end.year - birth.year - int((end.month, end.day) < (birth.month, birth.day))


def movement_history(days, profile, today):
    """Lu et al., doi:10.1007/s11357-025-01999-7. Never treat missing days as zero."""
    if not profile.get("birth_date"):
        return []
    birth = date.fromisoformat(profile["birth_date"])
    results = []
    for i in range(6, len(days)):
        week = days[i-6:i+1]
        end = date.fromisoformat(week[-1]["day"])
        years = age_on(birth, end)
        if end.isoformat() >= today or not 20 <= years <= 85:
            continue
        if (end - date.fromisoformat(week[0]["day"])).days != 6 or not all(d.get("steps") for d in week):
            continue
        if len({d["sources"]["steps"] for d in week}) != 1:
            continue
        steps = [d["steps"] for d in week]
        peak, sd = max(steps), stdev(steps)
        estimate = 4.2390852 + 1.0824163 * years - .0012294 * peak + .0015739 * sd
        if 0 < estimate < 120:
            results.append({"day": end.isoformat(), "age": years, "movement_age": round(estimate, 1),
                            "peak": peak, "sd": round(sd, 1), "source": week[0]["sources"]["steps"]})
    return results


# Only exact labels or LOINC codes and known units can suggest a value. Never auto-save a draw.
MARKERS = {
    "albumin": ({"1751-7", "albumin"}, {"g/l": 1, "g/dl": 10}),
    "creatinine": ({"2160-0", "creatinine", "serum creatinine"}, {"umol/l": 1, "mg/dl": 88.4}),
    "glucose": ({"2345-7", "glucose", "fasting glucose"}, {"mmol/l": 1, "mg/dl": 1 / 18.016}),
    "crp": ({"1988-5", "30522-7", "c-reactive protein", "crp", "hs-crp", "hscrp"}, {"mg/dl": 1, "mg/l": .1}),
    "lymph": ({"736-9", "lymphocytes", "lymphocytes %", "lymphocyte percentage"}, {"%": 1}),
    "mcv": ({"787-2", "mcv", "mean cell volume", "mean corpuscular volume"}, {"fl": 1}),
    "rdw": ({"788-0", "rdw", "rdw-cv", "red cell distribution width"}, {"%": 1}),
    "alp": ({"6768-6", "alkaline phosphatase", "alp"}, {"u/l": 1, "iu/l": 1}),
    "wbc": ({"6690-2", "wbc", "white blood cells", "white blood cell count"},
            {"10^9/l": 1, "10*9/l": 1, "10^3/ul": 1, "10*3/ul": 1, "k/ul": 1}),
}


def panel_drafts(items, profile):
    by_day = defaultdict(lambda: defaultdict(list))
    for row in items:
        if row["kind"] != "lab":
            continue
        key = (row.get("loinc") or row["title"]).lower()
        unit = row["unit"].lower().replace("µ", "u").replace("μ", "u").replace(" ", "")
        for marker, (labels, factors) in MARKERS.items():
            if key in labels and unit in factors:
                value = row["value"] * factors[unit]
                by_day[row["day"]][marker].append(round(value, 5))
    drafts = []
    for day, markers in sorted(by_day.items(), reverse=True):
        values = {k: v[0] for k, v in markers.items()
                  if len(v) == 1 and PANEL[k][2] <= v[0] <= PANEL[k][3]}
        if values:
            if profile.get("birth_date"):
                age = age_on(date.fromisoformat(profile["birth_date"]), date.fromisoformat(day))
                if 20 <= age <= 85:
                    values["age"] = age
            drafts.append({"day": day, **values})
    return drafts


FIELD_CATEGORY = {
    **{k: "sleep" for k in ("sleep", "deep", "rem", "light", "awake", "sleep_score", "sleep_hr_min")},
    **{k: "hrv_rhr" for k in ("hrv", "rhr", "hr", "stress", "recovery", "spo2", "respiration")},
    **{k: "steps" for k in ("steps", "distance", "kcal", "exercise")},
    **{k: "body" for k in ("weight", "vo2", "glucose", "load")},
}
DEFAULT_PRIORITY = {
    "Manual": 100, "COROS": 90, "Garmin": 90, "COROS Watch": 85, "FIT": 80, "TCX": 70, "GPX": 60,
    "Intervals.icu": 55, "Apple Health": 40,
}


def priority(source, profile=None, category=None):
    if source == "Manual":
        return 1000
    if profile:
        prefs = profile.get("source_preferences") or {}
        if category and prefs.get(category) == source:
            return 950
        order = profile.get("source_priority") or []
        if source in order:
            return 900 - order.index(source)
    return DEFAULT_PRIORITY.get(source, 50)


def sport_key(sport):
    sport = sport.lower()
    for key, aliases in {"run": ("run", "treadmill"), "ride": ("ride", "bike", "cycl", "bik"),
                         "walk": ("walk",), "strength": ("strength", "weight"), "swim": ("swim",)}.items():
        if any(word in sport for word in aliases):
            return key
    return sport


def same_session(a, b):
    if a["source"] == b["source"]:
        return False
    if a.get("provider_id") and b.get("provider_id"):
        return a["provider_id"] == b["provider_id"]
    if a.get("coros_id") and b.get("coros_id"):  # a COROS summary and its original file
        return a["coros_id"] == b["coros_id"]
    same_sport = sport_key(a["sport"]) == sport_key(b["sport"])
    if a.get("time") and b.get("time"):
        def seconds(t):
            h, m, s = map(int, t.split(":"))
            return h * 3600 + m * 60 + s
        # A watch does not name every sport: its plain "Workout" is another source's Golf when both start and last alike.
        unnamed = "Workout" in (a["sport"], b["sport"]) and abs(a["duration"] - b["duration"]) <= 1
        return (same_sport or unnamed) and abs(seconds(a["time"]) - seconds(b["time"])) <= 60
    da, db_ = a.get("distance"), b.get("distance")
    both = da is not None and db_ is not None
    if both and abs(da - db_) > max(.02, .01 * max(da, db_)):
        return False
    # Providers name sports differently (Hike/Hiking) and indoor sessions lack distance;
    # a duration within a few seconds on the same day is then the deciding match.
    return abs(a["duration"] - b["duration"]) < (.2 if same_sport and both else .1)


def clamp(x, cap=100):
    return max(0, min(cap, x))


def exercise_load(a):
    effort = a.get("effort")
    if effort is None:
        effort = max(1, min(10, (a["avg_hr"] - 70) / 13)) if a.get("avg_hr") else 3
    return a["duration"] * effort


def score(day, history, goal):
    baseline = {}
    for key in ("hrv", "rhr"):
        values = [d[key] for d in history if key in d and d["sources"].get(key) == day["sources"].get(key)]
        if len(values) >= 3:
            baseline[key] = round(median(values), 1)
    day["baseline"] = baseline
    if "sleep" in day and "sleep_score" not in day:
        efficiency = day["sleep"] / max(1, day["sleep"] + day.get("awake", 0))
        day["sleep_score"] = round(clamp(day["sleep"] / goal * 100) * (.8 + .2 * efficiency))
    if "recovery" not in day and "sleep_score" in day and baseline:
        parts = [(.45, day["sleep_score"])]
        if "hrv" in baseline and baseline["hrv"] > 0:
            parts.append((.35, clamp(75 + (day["hrv"] / baseline["hrv"] - 1) * 125)))
        if "rhr" in baseline:
            parts.append((.20, clamp(75 + (baseline["rhr"] - day["rhr"]) * 4)))
        day["recovery"] = round(sum(w * x for w, x in parts) / sum(w for w, _ in parts))
    if "strain" in day and "recovery" in day and "stress" in day:
        day["energy"] = round(clamp(day["recovery"] - 55 * day["strain"] / 21 - .2 * day["stress"]))


def summarize(rows, profile):
    days = {}
    daily_rank = {}
    activities = defaultdict(list)
    other = []
    duplicates = 0
    # A single source supplies each daily field. Never sum overlapping device totals.
    for row in sorted(rows, key=lambda r: ("gap_mps" in r, "power20" in r, bool(r.get("trace")),
                                           priority(r["source"], profile, "activity" if r["kind"] == "activity" else None),
                                           r.get("updated", "")), reverse=True):
        if retired(row):
            continue
        row = row.copy()
        kind, day = row["kind"], row["day"]
        if kind == "daily":
            target = days.setdefault(day, {"day": day, "sources": {}})
            ranks = daily_rank.setdefault(day, {})
            for key in DAILY.keys() & row.keys():
                rank = (priority(row["source"], profile, FIELD_CATEGORY.get(key)), row.get("updated", ""))
                if key not in target or rank > ranks[key]:
                    target[key] = row[key]
                    target["sources"][key] = row["source"]
                    ranks[key] = rank
                    if key == "steps":
                        if "step_hours" in row:
                            target["step_hours"] = row["step_hours"]
                        else:
                            target.pop("step_hours", None)
        elif kind == "activity":
            match = next((a for a in activities[day] if same_session(a, row)), None)
            if match:
                duplicates += 1
                match.setdefault("also", []).append(row["source"])
                if match["sport"] == "Workout":
                    match["sport"] = row["sport"]
                for k in ("avg_hr", "max_hr", "kcal", "cadence", "power", "elevation", "distance", "effort",
                          "best_efforts", "elapsed_seconds", "weighted_power", "power20", "title", "coros_id", "provider_id"):
                    if k in row:
                        match.setdefault(k, row[k])
                if row.get("stats"):  # A second recording may hold what the first lacks, such as running form.
                    match["stats"] = row["stats"] | match.get("stats", {})
                if row.get("race"):
                    match["race"] = True
                if match.get("estimated_duration") and not row.get("estimated_duration"):
                    match["duration"] = row["duration"]
                    match.pop("estimated_duration")
                continue
            if row.pop("trace", None):
                row["has_trace"] = True
            activities[day].append(row)
            other.append(row)
        else:
            if kind == "panel":
                row["pheno_age"] = pheno_age(row)
            elif kind == "journal":  # entries from older versions carry fields that are no longer read
                row = {k: row[k] for k in ("id", "kind", "day", "source", "updated", "file", "mood", "note") if k in row}
            other.append(row)
    for day, sessions in activities.items():
        target = days.setdefault(day, {"day": day, "sources": {}})
        target["training"] = round(sum(a["duration"] for a in sessions), 1)
        target["workout_km"] = round(sum(a.get("distance", 0) for a in sessions), 3)
        target["effort_load"] = round(sum(exercise_load(a) for a in sessions), 1)
    ordered = []
    start = 0
    for key in sorted(days):
        day = days[key]
        if "steps" in day or "effort_load" in day or "exercise" in day:
            effort = max(day.get("steps", 0) / 100, day.get("effort_load", day.get("exercise", 0) * 3))
            day["strain"] = round(21 * (1 - math.exp(-effort / 320)), 1)
        cutoff = (date.fromisoformat(key) - timedelta(days=28)).isoformat()
        while start < len(ordered) and ordered[start]["day"] < cutoff:
            start += 1
        score(day, ordered[start:], profile["sleep_goal"])
        ordered.append(day)
    other.sort(key=lambda r: (r["day"], r.get("time", ""), r.get("updated", "")), reverse=True)
    return ordered, other, duplicates


def personal_days(days, items):
    """Join the journal's mood for the owner only, never for personal API clients."""
    merged = {d["day"]: d.copy() for d in days}
    for i in items:
        if i["kind"] == "journal" and "mood" in i:
            merged.setdefault(i["day"], {"day": i["day"], "sources": {}, "baseline": {}})["mood"] = i["mood"]
    return [merged[k] for k in sorted(merged)]


METRICS = {
    "sleep_hr_min": ("Lowest sleeping HR", "bpm"),
    "hrv": ("HRV", "ms"), "rhr": ("Resting heart rate", "bpm"), "sleep": ("Sleep", "min"),
    "recovery": ("Recovery", "%"), "steps": ("Steps", "steps"), "strain": ("Strain", "/21"),
    "stress": ("Stress", "/100"), "energy": ("Energy", "%"), "hr": ("Heart rate", "bpm"),
    "spo2": ("Blood oxygen", "%"), "training": ("Workout time", "min"), "workout_km": ("Workout distance", "km"),
    "effort_load": ("Training load estimate", "AU"), "vo2": ("VO2 max", "ml/kg/min"),
    "respiration": ("Breathing rate", "/min"), "weight": ("Weight", "kg"),
    "glucose": ("Blood glucose", "mg/dL"), "kcal": ("Active energy", "kcal"),
    "sleep_score": ("Sleep score", "%"), "deep": ("Deep sleep", "min"), "rem": ("REM", "min"),
    "light": ("Light sleep", "min"), "awake": ("Awake", "min"), "exercise": ("Exercise", "min"),
    "load": ("Device training load", "AU"), "distance": ("Daily distance", "km"),
    "mood": ("Mood", "/5"),
}


DURATIONS = {"sleep", "deep", "rem", "light", "awake", "training", "exercise"}


def hours_minutes(minutes):
    m = round(minutes)
    return f"{m // 60}h {m % 60}m" if m >= 60 else f"{m}m"


def statistics(days):
    out = {}
    for key in METRICS:
        pairs = [(d["day"], d[key]) for d in days if key in d]
        if pairs:
            vals = [v for _, v in pairs]
            out[key] = {"mean": round(fmean(vals), 2), "min": min(vals), "max": max(vals),
                        "days": len(vals), "first": pairs[0], "last": pairs[-1]}
    return out


def correlation(days, x, y):
    pairs = [(d[x], d[y]) for d in days if x in d and y in d]
    if len(pairs) < 5:
        return None
    a, b = map(fmean, zip(*pairs))
    xx = sum((u - a)**2 for u, _ in pairs)
    yy = sum((v - b)**2 for _, v in pairs)
    if not xx or not yy:
        return None
    r = sum((u - a) * (v - b) for u, v in pairs) / math.sqrt(xx * yy)
    return {"r": round(r, 2), "n": len(pairs)}


def metric_keys(question):
    q = question.lower()
    aliases = {"rhr": ("resting",), "hr": ("heart rate", "pulse"), "hrv": ("heart rate variability",),
               "sleep_hr_min": ("sleeping heart rate", "sleep low", "sleeping hr"),
               "training": ("fitness", "workout", "running"), "sleep_score": ("sleep score",),
               "workout_km": ("distance", "mileage"), "effort_load": ("load",), "spo2": ("oxygen",),
               "kcal": ("calories",), "respiration": ("breathing",)}
    keys = [k for k in METRICS if re.search(rf"\b{re.escape(k)}\b", q)
            or any(a in q for a in aliases.get(k, ()))]
    if "hr" in keys and ("rhr" in keys or "sleep_hr_min" in keys or "heart rate variability" in q):
        keys.remove("hr")
    return keys


def measurement(key, value, us, suffix=True):
    if key in DURATIONS:
        return hours_minutes(value)
    unit = METRICS[key][1]
    if us and unit == "km":
        value, unit = round(value / 1.609344, 2), "mi"
    elif us and unit == "kg":
        value, unit = round(value * 2.2046226, 1), "lb"
    return f"{value:g} {unit}" if suffix else f"{value:g}"


def local_answer(question, days, items, focus, *, us=False):
    q = question.lower()
    stats = statistics(days)
    keys = metric_keys(question)
    if any(term in q for term in ("summary", "report", "summarize my week", "summarize my month")):
        keys = [k for k in ("recovery", "sleep", "hrv", "steps", "training", "mood") if k in stats]
    if not keys:
        keys = [k for k in ("recovery", "sleep", "hrv", "steps", "training") if k in stats][:3]
    result = [f'{days[0]["day"]} to {days[-1]["day"]} | {len(days)} {"day" if len(days) == 1 else "days"} with data' if days else
              "No watch measurements in this range. Import a file, sync a device or widen the dates."]
    for k in keys[:7]:
        name = METRICS[k][0]
        if k not in stats:
            result.append(f"{name}: no readings.")
            continue
        s = stats[k]
        if s["days"] == 1:
            result.append(f'{name}: {measurement(k, s["mean"], us)} on {s["last"][0]}.')
            continue
        result.append(f'{name}: {measurement(k, s["mean"], us)} on average across {s["days"]} days '
                      f'(range {measurement(k, s["min"], us, False)} to {measurement(k, s["max"], us, False)}). '
                      f'Latest: {measurement(k, s["last"][1], us)} on {s["last"][0]}.')
        if k in ("steps", "kcal", "distance", "training", "workout_km", "exercise") and re.search(r"\b(total|how many|how much)\b", q):
            result.append(f'Recorded total: {measurement(k, sum(d[k] for d in days if k in d), us)}.')
        if any(word in q for word in ("highest", "lowest", "most", "least", "longest", "shortest")):
            high = any(word in q for word in ("highest", "most", "longest"))
            best = (max if high else min)((d for d in days if k in d), key=lambda d: d[k])
            result.append(f'{"Highest" if high else "Lowest"} {name}: {measurement(k, best[k], us)} on {best["day"]}.')
    if len(keys) >= 2:
        pair = correlation(days, *keys[:2])
        if pair:
            result.append(f'{METRICS[keys[0]][0]} vs {METRICS[keys[1]][0]}: Pearson r = {pair["r"]} '
                          f'over {pair["n"]} paired days. Association is not causation.')
    if any(s in q for s in ("training", "plan", "goal", "workout", "progress")):
        scheduled = [i for i in items if i["kind"] == "scheduled"]
        if scheduled:
            result.append(f'{sum(i["done"] for i in scheduled)} of {len(scheduled)} planned sessions marked complete.')
        if focus:
            result.append(f"Your focus: {focus}")
    return "\n\n".join(result)


def training_plan(data):
    start = date.fromisoformat(valid_day(data.get("start")))
    goal = text(data.get("goal"), "Goal")
    if goal not in ("Run 5K", "Run 10K", "Build endurance", "Cycling", "Strength"):
        raise Problem("Choose a supported training goal.")
    level = data.get("level")
    if level not in ("New", "Regular", "Experienced"):
        raise Problem("Choose your experience level.")
    weeks = integer(data.get("weeks"), "Weeks", 1, 16)
    minutes = integer(data.get("minutes"), "Session length", 15, 180)
    if not isinstance(data.get("days"), list):
        raise Problem("Choose training days.")
    days = set(integer(d, "Weekday", 0, 6) for d in data["days"])
    if not 1 <= len(days) <= 6:
        raise Problem("Choose one to six training days per week.")
    sport = {"Cycling": "Cycling", "Strength": "Strength"}.get(goal, "Running")
    label = f"{goal} · {weeks} weeks · {start}"
    plan = []
    dates = [start + timedelta(days=i) for i in range(7) if (start.weekday() + i) % 7 in days]
    for week in range(weeks):
        light = (week + 1) % 4 == 0 or (weeks > 2 and week == weeks - 1)
        progress = min(1, (.65 if level == "New" else .8) + week * .05)
        for idx, first in enumerate(dates):
            duration = max(15, round(minutes * progress * (.75 if light else 1)))
            if sport == "Strength":
                names = (["Chair squat", "Wall push-up", "Glute bridge"] if idx % 2 == 0
                         else ["Step-up", "Incline push-up", "Bird dog"])
                sets = {"New": 1, "Regular": 2, "Experienced": 3}[level]
                title = "Full body A" if idx % 2 == 0 else "Full body B"
                blocks = [{"label": n, "sets": 1 if light else sets, "reps": 8, "kg": 0} for n in names]
            else:
                long = idx == len(dates) - 1 and len(dates) > 1
                quality = idx == 1 and len(dates) >= 3 and not light and level != "New"
                if long:
                    duration = min(minutes, round(duration * (1.25 if goal == "Run 10K" else 1.12)))
                title = ("Easy intervals" if quality else "Long easy" if long else "Easy") + (
                    " ride" if sport == "Cycling" else " run / walk" if level == "New" else " run")
                blocks = [{"label": "Warm up gently", "minutes": 5}]
                if quality:
                    repeats = min(3 if goal == "Run 5K" else 2, (duration - 10) // 2)
                    work, extra = divmod(duration - 10 - repeats, repeats)
                    for rep in range(repeats):
                        blocks.extend([{"label": "Steady effort", "minutes": work + int(rep < extra)},
                                       {"label": "Easy", "minutes": 1}])
                else:
                    blocks.append({"label": "Conversational pace, breaks as needed", "minutes": duration - 10})
                blocks.append({"label": "Cool down", "minutes": 5})
            plan.append({"kind": "scheduled", "day": (first + timedelta(weeks=week)).isoformat(),
                         "sport": sport, "title": title, "duration": duration, "plan": label, "blocks": blocks,
                         "note": f'Week {week + 1} · {"Lighter week" if light else level} · Adjust to comfort.'})
    return plan
