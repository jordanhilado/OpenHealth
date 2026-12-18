"""Intersect timestamped heart rates with actual sleep stages, not an arbitrary night window."""

import json
import re
from datetime import datetime, timedelta


def asleep_minimum(stages, readings):
    asleep = [(a, b) for a, b, label in stages if label.lower().startswith("asleep")
              or label.lower() in ("rem", "deep", "light", "core")]
    awake = [(a, b) for a, b, label in stages if label.lower() == "awake"]
    if not asleep:
        return None
    lowest = None
    for t, hr in readings:
        if (1 <= hr <= 300 and (lowest is None or hr < lowest) and any(a <= t < b for a, b in asleep)
                and not any(a <= t < b for a, b in awake)):
            lowest = hr
    return lowest


def instant(value, zone):
    if isinstance(value, (int, float)):
        return value / 1000 if value > 1e11 else value
    if not isinstance(value, str):
        raise ValueError("Missing timestamp")
    d = datetime.fromisoformat(value)
    return (d if d.tzinfo else d.replace(tzinfo=zone)).timestamp()


def coros_values(result):
    def walk(obj):
        if isinstance(obj, str):
            if obj.startswith('"'):  # COROS can JSON-encode its text replies
                try:
                    obj = json.loads(obj)
                except json.JSONDecodeError:
                    pass
            yield from obj.splitlines() if isinstance(obj, str) else walk(obj)
        elif isinstance(obj, dict):
            yield obj
            for child in obj.values():
                if isinstance(child, (dict, list)):
                    yield from walk(child)
        elif isinstance(obj, list):
            for child in obj:
                yield from walk(child)
    yield from walk(result.get("structuredContent"))
    for part in result.get("content", []):
        if part.get("type") == "text":
            yield from walk(part.get("text"))


def coros_stages(result, zone):
    stages = []
    for value in coros_values(result):
        if isinstance(value, dict):
            stage = value.get("stage", value.get("sleepStage"))
            if not isinstance(stage, str):
                continue
            a = value.get("startTime", value.get("start", value.get("startTimestamp")))
            b = value.get("endTime", value.get("end", value.get("endTimestamp")))
        else:
            stage_match = re.search(r"\b(awake|deep|light|rem|asleep)\b", value, re.I)
            times = re.findall(r"\d{4}-\d\d-\d\d[ T]\d\d:\d\d(?::\d\d)?(?:Z|[+-]\d\d:\d\d)?", value)
            if not stage_match or len(times) != 2:
                continue
            stage, (a, b) = stage_match[1], times
        try:
            a, b = instant(a, zone), instant(b, zone)
        except (ValueError, OverflowError):
            continue
        if 0 < b - a <= 86400:
            stages.append((a, b, stage.lower()))
    return stages


def coros_pulse(result, day, zone):
    midnight = datetime.combine(day, datetime.min.time(), zone)
    for value in coros_values(result):
        if isinstance(value, dict):
            t = value.get("timestamp", value.get("time"))
            hr = value.get("heartRate", value.get("hr"))
            if t is not None and isinstance(hr, (int, float)):
                try:
                    yield instant(t, zone), hr
                except (ValueError, OverflowError):
                    continue
            continue
        row = re.match(r"^\s*\|?\s*([01]?\d|2[0-3]):00(?:\s*\||\s+)\s*(.+)", value)
        if not row:
            continue
        cells = re.split(r"[|,\s]+", row[2].strip(" |"))
        if len(cells) != 60:
            continue
        for minute, cell in enumerate(cells):
            for observation in cell.split("/"):
                m = re.fullmatch(r"(\d{1,3})(?:\+(\d{1,2})s?)?", observation)
                if m and int(m[2] or 0) < 60:
                    t = midnight + timedelta(hours=int(row[1]), minutes=minute, seconds=int(m[2] or 0))
                    yield t.timestamp(), int(m[1])
