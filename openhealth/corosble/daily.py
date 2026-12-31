"""Decoder for the watch's daily-history file (file 5): heart rate, steps, sleep, HRV and stress.

Adapted from CorosLink's corosDailyRecord.ts (see the package notice). Record layouts, all
little-endian, times in seconds since 2014-01-01 UTC:
  0   u32 time, i8 time zone in quarter hours; applies to the records after it
  1   u24 minute, u8 heart rate, u8 flags (bit 4: measured automatically)
  2   u24 start minute, u24 end minute, u8 active seconds, u32 (bits 0-19 calories x 4, bits 20-31 steps)
  4   u32 time, u8 sleep status (0xFA start; 1 awake, 3 light, 4 deep, 5 REM; 0xFB/0xFD/0xFF end)
  15  u8 count, 5 bytes, then that many (u32 time, u8 sleep status): a whole night, as a PACE 3 writes it
      after waking. It stands on its own, so the night is reported even when the file began part-way through it
  8/1 u32 time, i8 zone, then bit fields: RMSSD ms at bit 3, breathing rate x 1000 at bit 73 (36 bytes)
  8/3 u32 time, i8 zone, u8 heart rate, u8 HRV, u8, u16 (bits 0-5 breathing rate, 6-12 SpO2): a Health Check
  8/4 u32 time, i8 zone, u8 stress (21 bytes)
  10  u32 time, u8 heart rate: a reading taken on request

The watch starts this file again whenever the phone app syncs it, so one read can begin part-way
through a day or a night, and what was recorded between a read and the restart is never seen.
`read` notes the stretch of time a file covers, `merge` joins reads, and `days` reports a total
only where the stretches leave no gap.
"""

from datetime import UTC, datetime, timedelta

from . import protocol

SLEEP_START = 0xFA
SLEEP_END = (0xFB, 0xFD, 0xFF)
STAGES = {1: "awake", 3: "light", 4: "deep", 5: "rem"}
MIN_TIME = 100_000_000  # Smaller values in kind 4 are not sleep events.
MAX_SLEEP = 48 * 3600
KEEP = 4 * 86400
SLACK = 600  # A file's first record can trail its start by a few minutes.
SETTLING = 2 * 3600  # HRV readings this long before a night starts count towards it, as COROS counts them.


def _bits(field, shift, width):
    return (int.from_bytes(field, "little") >> shift) & ((1 << width) - 1)


def _empty():
    return {"hr": {}, "spot": {}, "slots": {}, "sleep": {}, "stress": {}, "hrv": {}, "checks": {}, "spans": [],
            "nights": [], "zone": None}


def read(data, until=None):
    """The readings in one file, keyed by time so that two reads of the same record are one reading.
    `until` is when the file was read; without it the file covers up to its last record."""
    out = _empty()
    zone, seen = 0, []
    u32 = lambda body, at: int.from_bytes(body[at:at + 4], "little") + protocol.MOBILE_EPOCH
    for _, kind, body in protocol.walk_records(data)[0]:
        size = len(body)
        if kind == 0 and size >= 5:
            zone = int.from_bytes(body[4:5], "little", signed=True) * 15
            if int.from_bytes(body[:4], "little") >= MIN_TIME:
                seen.append(u32(body, 0))
        elif kind == 1 and size >= 5:
            at = int.from_bytes(body[:3], "little") * 60 + protocol.MOBILE_EPOCH
            if 25 <= body[3] <= 250:
                out["hr"][at] = [body[3], zone]
            seen.append(at)
        elif kind == 10 and size >= 5 and 25 <= body[4] <= 250:
            out["spot"][u32(body, 0)] = [body[4], zone]
        elif kind == 2 and size >= 11:
            at = int.from_bytes(body[:3], "little") * 60 + protocol.MOBILE_EPOCH
            packed = int.from_bytes(body[7:11], "little")
            previous = out["slots"].get(at, [0, 0, 0, zone])
            out["slots"][at] = [previous[0] + (packed >> 20), previous[1] + (packed & 0xFFFFF) // 4,
                                previous[2] + body[6], zone]
            seen.append(at)
        elif kind == 4 and size == 5 and int.from_bytes(body[:4], "little") >= MIN_TIME:
            out["sleep"][u32(body, 0) << 8 | body[4]] = zone  # A night can start and enter a stage in one second.
            seen.append(u32(body, 0))
        elif kind == 15 and size >= 6 and size == 6 + 5 * body[0]:
            events = [(u32(body, at), body[at + 4]) for at in range(6, size, 5)
                      if int.from_bytes(body[at:at + 4], "little") >= MIN_TIME]
            out["sleep"].update({at << 8 | status: zone for at, status in events})
            if events and events[0][1] == SLEEP_START and events[-1][1] in SLEEP_END:
                out["nights"].append([events[0][0], events[-1][0]])  # Whole in itself, whatever else the file lacks.
        elif kind == 8 and size >= 7:
            at, own = u32(body, 1), int.from_bytes(body[5:6], "little", signed=True) * 15
            if body[0] == 4 and size == 21 and 1 <= body[6] <= 100:
                out["stress"][at] = [body[6], own]
            elif body[0] == 3 and size >= 13:
                vitals = int.from_bytes(body[9:11], "little")
                out["checks"][at] = [body[6], body[7], vitals & 0x3F, (vitals >> 6) & 0x7F, own]
            elif body[0] == 1 and size == 36:
                field = body[6:]
                out["hrv"][at] = [_bits(field, 3, 29), _bits(field, 73, 17) / 1000, own]
    limit = until if until is not None else max(seen, default=0)
    seen = [at for at in seen if limit - 30 * 86400 <= at <= limit + 86400]
    if seen:
        out["spans"] = [[min(seen), max(limit, min(seen))]]
        out["zone"] = zone
    return out


def merge(*reads, now=None):
    """One set of readings from several reads, keeping the last few days. Later reads win a shared time,
    except step slots, where the fuller count wins (a slot is still filling when it is first read)."""
    out = _empty()
    for one in reads:
        for name in ("hr", "spot", "sleep", "stress", "hrv", "checks"):
            out[name].update({int(at): value for at, value in one.get(name, {}).items()})
        for at, value in one.get("slots", {}).items():
            if int(at) not in out["slots"] or value[0] >= out["slots"][int(at)][0]:
                out["slots"][int(at)] = value
        out["spans"] += [list(span) for span in one.get("spans") or []]
        out["nights"] += [list(night) for night in one.get("nights") or [] if list(night) not in out["nights"]]
        out["zone"] = one["zone"] if one.get("zone") is not None else out["zone"]
    joined = []
    for start, end in sorted(out["spans"]):
        if joined and start <= joined[-1][1] + SLACK:
            joined[-1][1] = max(joined[-1][1], end)
        else:
            joined.append([start, end])
    floor = (max((end for _, end in joined), default=0) if now is None else now) - KEEP
    for name in ("hr", "spot", "slots", "stress", "hrv", "checks"):
        out[name] = {at: value for at, value in out[name].items() if at >= floor}
    out["sleep"] = {at: zone for at, zone in out["sleep"].items() if at >> 8 >= floor}
    out["spans"] = [[max(start, floor), end] for start, end in joined if end >= floor]
    out["nights"] = [night for night in out["nights"] if night[0] >= floor]
    return out


def covered(readings, start, end):
    """Whether one unbroken stretch of the readings runs from `start` to `end`."""
    return any(a - SLACK <= start and end <= b + SLACK for a, b in readings.get("spans") or [])


def _local(at, zone):
    return datetime.fromtimestamp(at, UTC) + timedelta(minutes=zone)


def sleeps(readings):
    """Completed sleeps, oldest first: start, end, zone, [(start, end, stage)] and the minutes in each stage."""
    out, draft = [], None
    order = lambda code: (code >> 8, 0 if code & 255 == SLEEP_START else 2 if code & 255 in SLEEP_END else 1)
    for code in sorted(readings["sleep"], key=order):
        at, status, zone = code >> 8, code & 255, readings["sleep"][code]
        if status == SLEEP_START:
            draft = {"start": at, "zone": zone, "changes": []}
        elif draft and status in SLEEP_END:
            changes = [c for c in draft["changes"] if c[0] < at]
            if changes and 0 < at - draft["start"] <= MAX_SLEEP and (not out or draft["start"] >= out[-1]["end"]):
                spans = [(a, b, stage) for (a, stage), b in zip(changes, [c[0] for c in changes[1:]] + [at])]
                seconds = dict.fromkeys(STAGES.values(), 0)
                for a, b, stage in spans:
                    seconds[stage] += b - a
                seconds["awake"] = (at - draft["start"]) - seconds["light"] - seconds["deep"] - seconds["rem"]
                out.append({"start": draft["start"], "end": at, "zone": draft["zone"], "stages": spans,
                            "minutes": {stage: round(value / 60, 1) for stage, value in seconds.items()}})
            draft = None
        elif draft and status in STAGES:
            draft["changes"].append((at, STAGES[status]))
    return out


def days(readings, counts=None, now=None):
    """Daily values by local day, as the dashboard stores them.

    Steps and calories are counted from a known point to the end of the day (or to `now`, for today):
    from midnight when the readings run unbroken from there, which also gives the steps by hour, or
    else from the watch's own running count, `counts` = {day: [time read, steps, kcal]}. A day with a
    gap after both gets no total, and one that is not covered whole gets no average pulse."""
    out = {}
    target = lambda at, zone: out.setdefault(_local(at, zone).date().isoformat(), {})
    if now is None:
        now = max((end for _, end in readings.get("spans") or []), default=0)
    zones, slots = {}, {}
    for at, (count, small, _, zone) in readings["slots"].items():
        day = _local(at, zone).date().isoformat()
        zones[day] = zone
        slots.setdefault(day, []).append((at, count, small, _local(at, zone).hour))
    for name in ("hr", "stress"):
        for at, value in readings[name].items():
            zones.setdefault(_local(at, value[-1]).date().isoformat(), value[-1])
    bounds = {}
    for day in {*zones, *(counts or {})}:
        zone = zones.get(day, readings.get("zone"))
        if zone is not None:
            start = int(datetime.fromisoformat(day).replace(tzinfo=UTC).timestamp()) - zone * 60
            bounds[day] = (start, min(start + 86400, now))
    for day, (start, end) in bounds.items():
        rows = slots.get(day, [])
        if rows and covered(readings, start, end):
            hours = [None] * 24
            for _, count, _, hour in rows:
                hours[hour] = (hours[hour] or 0) + count
            out.setdefault(day, {}).update(steps=sum(row[1] for row in rows), step_hours=hours,
                                           kcal=round(sum(row[2] for row in rows) / 1000))
        elif day in (counts or {}):
            read, steps, kcal = counts[day]
            if read >= end - SLACK or covered(readings, read, end):
                later = [row for row in rows if row[0] >= read]
                out.setdefault(day, {}).update(steps=steps + sum(row[1] for row in later),
                                               kcal=kcal + round(sum(row[2] for row in later) / 1000))
    for day, (read, steps, kcal) in (counts or {}).items():
        if day not in bounds and read >= now - SLACK:  # Nothing else read yet: the count stands alone.
            out.setdefault(day, {}).update(steps=steps, kcal=kcal)
    pulse = {}
    for at, (bpm, zone) in readings["hr"].items():
        pulse.setdefault(_local(at, zone).date().isoformat(), []).append(bpm)
    for day, values in pulse.items():
        start = bounds[day][0]
        if len(values) >= 100 and start + 86400 <= now + SLACK and covered(readings, start, start + 86400):
            out.setdefault(day, {})["hr"] = round(sum(values) / len(values))
    stress = {}
    for at, (value, zone) in readings["stress"].items():
        stress.setdefault(_local(at, zone).date().isoformat(), []).append(value)
    for day, values in stress.items():
        if covered(readings, *bounds[day]):  # An evening's readings are not the day's average.
            out.setdefault(day, {})["stress"] = round(sum(values) / len(values))
    for at in sorted(readings["checks"]):
        _, _, _, spo2, zone = readings["checks"][at]
        if 50 <= spo2 <= 100:
            target(at, zone)["spo2"] = spo2
    longest = {}
    for sleep in sleeps(readings):
        sleep["covered"] = covered(readings, sleep["start"], sleep["end"])
        if not sleep["covered"] and [sleep["start"], sleep["end"]] not in (readings.get("nights") or []):
            continue  # Stage changes are missing, so the time in each stage is unknown.
        day = _local(sleep["end"], sleep["zone"]).date().isoformat()
        asleep = sum(sleep["minutes"][stage] for stage in ("light", "deep", "rem"))
        if asleep > longest.get(day, (0,))[0]:
            longest[day] = (asleep, sleep)
    for day, (asleep, sleep) in longest.items():
        row = out.setdefault(day, {})
        row.update(sleep=round(asleep, 1), **{stage: sleep["minutes"][stage] for stage in STAGES.values()})
        row["awake"] = max(0, row["awake"])
        if not sleep["covered"]:
            continue  # The night came whole, but the pulse and HRV readings taken during it did not.
        resting = [(a, b) for a, b, stage in sleep["stages"] if stage != "awake"]
        rates = [bpm for at, (bpm, _) in readings["hr"].items() if any(a <= at < b for a, b in resting)]
        if rates:
            row["sleep_hr_min"] = min(rates)
        night = [value for at, value in readings["hrv"].items() if sleep["start"] - SETTLING <= at <= sleep["end"]]
        if rmssd := [value[0] for value in night if 0 < value[0] <= 1500]:
            row["hrv"] = sum(rmssd) // len(rmssd)
        if breaths := [value[1] for value in night if 4 <= value[1] <= 60]:
            row["respiration"] = round(sum(breaths) / len(breaths), 1)
    return {day: row for day, row in out.items() if row}
