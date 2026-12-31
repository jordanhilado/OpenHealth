"""Activities in the watch's sport-record file (SyncData file 14). No Bluetooth, no credentials.

Ported from corosSportRecord.ts in CorosLink (https://github.com/JunAkerBuilds/CorosLink, MIT; the licence is in
the package docstring). CorosLink reads what a PACE 4 writes: samples as delta-packed kind 8 records. A PACE 3
recording on firmware 3.12 writes the same event records (kind 4) but keeps its samples in fixed-width kind 1
records, its GPS track in kind 0 records, and opens every page with the activity's start time (kind 7). Both forms
are read. A summary's layout depends on the sport: it is read with the layout known for the sport, or with one that
agrees with the activity's own pauses and heart-rate samples, and otherwise left unread.
"""

import hashlib
import struct
from bisect import bisect_right

from ..model import left_share
from .protocol import KIND_MARKER, KIND_PADDING, MOBILE_EPOCH, PAGE, walk_records

MAX_ACTIVITY = 7 * 86_400  # A stop further from its start is a damaged time stamp, not an activity.
MAX_FILE_SECONDS = 1000 * 3600  # Activity time decoded from one file, newest first.
MAX_SAMPLES = 300_000
MAX_LAPS = 500
WINDOW_SLACK = 86_400  # Auto-pause may stop the timer without a pause record.
BAD = (ValueError, TypeError, IndexError, KeyError, OverflowError, ArithmeticError, struct.error)

GPS, FIXED, INFO, PAGE_START, PACKED = 0, 1, 4, 7, 8  # Record kinds.
# First byte of an INFO record.
START, PAUSE, RESUME, SAVED, LAP, SUMMARY, LAP_POWER, TRAINING, TOTALS = 0, 1, 2, 3, 4, 5, 6, 15, 20
KEPT = 1  # Byte 4 of the save record. Anything else is an activity the wearer discarded on the watch.
# A custom sport has no summary record. Its totals are a protobuf message: these fields of message type 4.
TOTAL_TIMER, TOTAL_DISTANCE, TOTAL_ENERGY, TOTAL_HEART, TOTAL_HIGHEST, TOTAL_LOWEST = 11, 16, 25, 26, 27, 28
CADENCE, HEART, ALTITUDE, SPEED, DISTANCE, POWER, TEMPERATURE, DYNAMICS = 0, 2, 5, 6, 7, 8, 9, 0x26  # Series channels.
GROUND, BALANCE, HEIGHT, RATIO = 1, 2, 3, 4  # Groups of DYNAMICS: ms, share on the left foot, mm, per mille.
POSITION, TIMED_POSITION = 0x28, 0x2C  # Delta-packed GPS: group 0 longitude, 1 latitude, 2 time; 1e-7 degrees.
USED = {CADENCE, HEART, ALTITUDE, SPEED, DISTANCE, POWER, TEMPERATURE, DYNAMICS, POSITION, TIMED_POSITION}

# COROS's sport type for each device sport code (start record byte 13), and the names shown for them.
SPORT_TYPES = (100, 101, 301, 300, 200, 102, 201, 105, 104, 400, 401, 501, 500, 502, 103, 600, 402, 700, 701, 702, 704,
               705, 706, 503, 106, 708, 900, 800, 901, 98, 204, 203, 202, 205, 707, 709, 801, 710, 902, 1000, 1001, 1002,
               1003, 1004, 903, 904, 905, 906, 1100, 1101, 1005, 711, 712, 713, 714, 715, 802, 1006, 1200)
NAMES = {100: "Outdoor Run", 101: "Indoor Run", 102: "Trail Run", 103: "Track Run", 104: "Hike", 900: "Walk",
         200: "Bike", 201: "Indoor Bike", 300: "Pool Swim", 301: "Open Water Swim", 400: "Gym Cardio", 402: "Strength",
         500: "Ski", 501: "Snowboard", 901: "Jump Rope", 1002: "Basketball", 1004: "Pickleball"}
INDOOR_RUN, HIKE, POOL, OPEN_WATER = 101, 104, 300, 301
RUNS, SWIMS = {100, 101, 102, 103}, {POOL, OPEN_WATER}
SWIM_RESTS, SWIM_INTERVALS = {0x14, 0x48}, {0x10, 0x40, 0x44, 0x4C}  # Lap byte 30; 0 is one length.

# Summary layouts: offsets of (distance cm u32, timer cs u32, small calories u32, average then highest heart rate).
# `_totals` reads what follows. A sport outside LAYOUTS gets these four values only, and only from a layout that fits.
# ASSUMED sports have not been seen from a PACE 3, so their layout has to fit as well.
RUN, SNOW, ROPE = (0, 4, 10, 22), (0, 4, 14, 26), (None, 2, 8, 14)
SIZES = {RUN: 47, SNOW: 34, ROPE: 36}
LAYOUTS = {100: RUN, 101: RUN, 102: RUN, 103: RUN, HIKE: RUN, 900: RUN, POOL: RUN, OPEN_WATER: RUN, 501: SNOW, 901: ROPE}
ASSUMED = {102, 900}


def _u16(data, at):
    return data[at] | data[at + 1] << 8


def _u32(data, at):
    return int.from_bytes(data[at:at + 4], "little")


def _signed(value, bits):
    return value - (1 << bits) if value >> (bits - 1) else value


def _some(value):
    return value if value and value > 0 else None


def _sport(code):
    return SPORT_TYPES[code] if code < len(SPORT_TYPES) else 98


class _Draft:
    """One activity's records as the file gives them."""

    def __init__(self, start, sport, offset, whole=True):
        self.start, self.sport, self.offset, self.end_offset, self.whole = start, sport, offset, offset, whole
        self.ms = self.page = self.mark = None  # `page` is the last page start's count of the activity's pages.
        self.first = self.last = None  # Times of the first and last sample.
        self.pauses, self.resumes = [], []  # (time, ms)
        self.laps, self.lap_power, self.swim = {}, {}, {}
        self.summary = self.training = self.saved = self.totals = None
        self.pool = 0
        self.series = []  # (channel, time, interval, width, count, body); width 0 is a delta-packed body.
        self.cursor = {}  # Fixed-width channel: [width, interval, time of its next value].
        self.track = []  # Kind 0 bodies: a 15-byte fix, then 3-byte steps from it; an empty one ends the run of steps.

    def seen(self, ts):
        if not self.start <= ts <= self.start + MAX_ACTIVITY:
            return False
        self.first = ts if self.first is None else min(self.first, ts)
        self.last = ts if self.last is None else max(self.last, ts)
        return True

    def stop(self):
        """The stop record: the last pause, when no resume followed it."""
        return self.pauses[-1] if len(self.pauses) > len(self.resumes) else None

    def implausible(self):
        stop = self.stop()
        return bool(stop) and not self.start <= stop[0] <= self.start + MAX_ACTIVITY


def _bit_reader(data):
    """LSB-first reads; like the watch's reader, one past the end or wider than 32 bits gives 0."""
    number, size, position = int.from_bytes(data, "little"), len(data) * 8, 0

    def read(width):
        nonlocal position
        if not 0 < width <= 32:
            return 0
        if position + width > size:
            position = size
            return 0
        value = number >> position & ((1 << width) - 1)
        position += width
        return value
    return read


def unpack(packed):
    """Delta-packed samples as unsigned values of the stated size: u16 flags, u8 count, then a bitstream.
    Flags: bits 0-1 sample size (1 << n bytes), 2-7 width - 1, 8 variable width or base, 9-10 mode
    (0 constant step, 1 deltas, 2 deltas with offset, 3 absolute; absolute at width 64 is raw bytes)."""
    if len(packed) < 3:
        raise ValueError("Truncated series.")
    flags, count, data = _u16(packed, 0), packed[2], packed[3:]
    shift, width, mode, variable = flags & 3, ((flags & 0xFF) >> 2) + 1, flags >> 9 & 3, bool(flags & 0x100)
    mask = (1 << (8 << shift)) - 1
    read = _bit_reader(data)
    if not count:
        return []
    if mode == 3:
        size = 1 << shift
        if flags & 0x1FC == 0x1FC:
            if len(data) < count * size:
                raise ValueError("Truncated series.")
            return [int.from_bytes(data[i * size:(i + 1) * size], "little") for i in range(count)]
        base = read(read(6) + 1) if variable else 0
        return [read(width) + base & mask for _ in range(count)]
    value = read(read(6) + 1)
    offset = read(read(6) + 1) if mode in (0, 2) else 0
    extra = (read(read(3) + 1).bit_length() or 1) if variable else 0
    values, delta = [value & mask], 0
    for _ in range(count - 1):
        if mode:
            delta = read(read(extra) + width & 0xFF if variable and read(1) else width)
        step = delta + offset & mask  # Zigzag.
        value += -(step >> 1) - 1 if step & 1 else step >> 1
        values.append(value & mask)
    return values


def _filler(points, gap, fill):
    """Value at a second: the recorded one or, between samples at most `gap` apart, a linear, mean (floored)
    or nearest (the later one halfway) fill."""
    stamps = sorted(points)

    def at(ts):
        if ts in points:
            return points[ts]
        i = bisect_right(stamps, ts)
        if not 0 < i < len(stamps) or stamps[i] - stamps[i - 1] > gap:
            return None
        before, after = stamps[i - 1], stamps[i]
        a, b = points[before], points[after]
        if fill == "nearest":
            return b if (ts - before) * 2 >= after - before else a
        return a + (b - a) * (ts - before) / (after - before) if fill == "linear" else (a + b) // 2
    return at


def _fields(data):
    """The numbers and byte strings of one protobuf message, by field number. A damaged one gives what was read."""
    out, at = {}, 0

    def number():
        nonlocal at
        value = shift = 0
        while shift < 64:
            byte = data[at]
            at += 1
            value |= (byte & 127) << shift
            shift += 7
            if not byte & 128:
                return value
        raise ValueError("varint too long")
    try:
        while at < len(data):
            key = number()
            if key & 7 == 0:
                out[key >> 3] = number()
            elif key & 7 == 2:
                size = number()
                out[key >> 3] = bytes(data[at:at + size])
                at += size
            else:
                break
    except BAD:
        pass
    return out


def _drafts(data):
    """Activities in file order, their records sorted but not yet decoded. A page met twice counts once."""
    records, markers = walk_records(data)
    if not markers:
        return []
    # A page start names its activity, so a file that begins mid-activity still decodes (flagged `partial`). An
    # activity's first page is believed only when a start record somewhere in the file has the same time.
    starts = {_u32(body, 1) + MOBILE_EPOCH for _, kind, body in records
              if kind == INFO and len(body) >= 17 and body[0] == START}
    drafts, pages, current, repeated, page = [], set(), None, False, None
    for offset, kind, body in records:
        if kind == KIND_MARKER:
            digest = hashlib.blake2b(data[offset:offset + PAGE - offset % PAGE], digest_size=16).digest()
            repeated, page = digest in pages, offset
            pages.add(digest)
            continue
        opened, page = page, None
        if repeated or kind == KIND_PADDING:
            continue
        if kind == PAGE_START and opened is not None and len(body) >= 9:
            ts, number = _u32(body, 0) + MOBILE_EPOCH, _u16(body, 7)
            if not (current and current.start == ts):
                current = _Draft(ts, body[4], opened, whole=not number) if number or ts in starts else None
                if not current:
                    continue
                drafts.append(current)
            elif number == current.page:  # The page was read again, perhaps fuller: it replaces its first copy.
                cursor, series, track = current.mark
                current.cursor = {channel: state[:] for channel, state in cursor.items()}
                del current.series[series:], current.track[track:]
            elif current.page is not None and number != current.page + 1:
                # A page is missing, so values that continue an earlier page have lost their place.
                current.cursor.clear()
                current.track.append(b"")
            cursor = {channel: state[:] for channel, state in current.cursor.items()}
            current.page, current.mark = number, (cursor, len(current.series), len(current.track))
        elif kind == INFO and len(body) >= 5:
            current = _event(drafts, current, offset, body[0], body[1:])
        if not current:
            continue
        if kind == PACKED and len(body) >= 10 and sum(body[1:]) & 255 == body[0] and body[1] in USED:
            ts, interval = _u32(body, 3) + MOBILE_EPOCH, max(body[2], 1)
            if current.seen(ts) and current.seen(ts + interval * max(body[9] - 1, 0)):
                current.series.append((body[1], ts, interval, 0, body[9], body[7:]))
        elif kind == FIXED and len(body) >= 2:
            _fixed(current, body)
        elif kind == GPS and (len(body) == 3 or len(body) == 15 and current.seen(_u32(body, 0) + MOBILE_EPOCH)):
            current.track.append(body)
        current.end_offset = offset + 1 + (data[offset] & 1) + len(body)
    return drafts


def _event(drafts, current, offset, kind, info):
    ts = _u32(info, 0) + MOBILE_EPOCH
    if kind == START and len(info) >= 16:
        if not (current and current.start == ts):  # A repeated start record continues its activity.
            current = _Draft(ts, info[13], offset)
            drafts.append(current)
        if current.ms is None:
            current.sport, current.ms, current.pool = info[13], min(_u16(info, 14), 999), _u16(info, 6)
    elif not current:
        pass
    elif kind == PAUSE and len(info) >= 9:  # Pauses and resumes take turns, so one read a second time changes nothing.
        if len(current.pauses) == len(current.resumes) and ts >= (current.resumes[-1:] or [(current.start,)])[0][0]:
            current.pauses.append((ts, min(_u32(info, 5), 999)))
    elif kind == RESUME and len(info) >= 6:
        if len(current.resumes) < len(current.pauses) and ts >= current.pauses[-1][0]:
            current.resumes.append((ts, min(_u16(info, 4), 999)))
    elif kind == LAP and len(info) >= 38 and len(current.laps) + len(current.swim) < 4 * MAX_LAPS:
        if _sport(current.sport) not in SWIMS:
            current.laps.setdefault(_u16(info, 4), info)
        elif len(info) >= 42:
            # Lengths have their own numbers and drills repeat one, so a swim record is told apart by kind and end too.
            current.swim.setdefault((info[30], _u16(info, 4), ts, _u16(info, 40)), info)
    elif kind == LAP_POWER and len(info) >= 14 and len(current.lap_power) < 4 * MAX_LAPS:
        current.lap_power[_u16(info, 0)] = info
    elif kind == TRAINING and len(info) >= 0x2D and info[0] == 2:
        current.training = info
    elif kind == SUMMARY:
        current.summary = info
    elif kind == SAVED and len(info) >= 14:
        current.saved = info
    elif kind == TOTALS and len(info) >= 4:
        message = _fields(info[2:2 + _u16(info, 0)])
        if message.get(1) == 4 and isinstance(message.get(2), bytes):
            current.totals = {field: value for field, value in _fields(message[2]).items() if isinstance(value, int)}
    return current


def _fixed(draft, body):
    """A fixed-width series record. [channel][width << 1][u32 time][interval] opens a run of values after a start or
    resume, and [channel][count << 1 | 1][values, most significant bit first] continues it."""
    channel = body[0]
    if not body[1] & 1:
        if len(body) >= 7 and body[1] and body[6]:
            draft.cursor[channel] = [body[1] >> 1, body[6], _u32(body, 2) + MOBILE_EPOCH]
        return
    cursor, count = draft.cursor.get(channel), body[1] >> 1
    if not cursor:
        return
    width, interval, ts = cursor
    if not count or (count * width + 7) // 8 != len(body) - 2:
        del draft.cursor[channel]  # A damaged count: where the channel's next values belong is no longer known.
        return
    cursor[2] = ts + count * interval
    if channel in USED and width <= 32 and draft.seen(ts) and draft.seen(cursor[2] - interval):
        draft.series.append((channel, ts, interval, width, count, body))


def _samples(draft, end):
    """({(channel, group): {time: value}}, {(channel, group): largest gap to fill}, {time: (lat, lon)}) up to `end`.
    Decoded per activity, so only one activity's samples are in memory at a time."""
    points, gaps, segments, track = {}, {}, {}, {}
    for channel, ts, interval, width, count, body in draft.series:
        if width:
            number, top, group = int.from_bytes(body[2:], "big"), (len(body) - 2) * 8, 0
            values = [number >> top - (i + 1) * width & ((1 << width) - 1) for i in range(count)]
            if channel == ALTITUDE:
                values = [_signed(value, width) for value in values]
        else:
            try:
                values, group = unpack(body), _u16(body, 0) >> 11
            except BAD:
                continue  # A damaged series record; the rest of the activity is kept.
            if channel == ALTITUDE:  # Unpacked unsigned at its sample size; below zero is common before correction.
                values = [_signed(value, 8 << (_u16(body, 0) & 3)) for value in values]
        if channel in (POSITION, TIMED_POSITION):
            segments.setdefault((channel, group), []).append((ts, interval, values))
            continue
        if channel == TEMPERATURE:  # Stored unsigned, so values past 127 are below zero.
            values = [_signed(v, 16) if v >= 0x8000 else _signed(v, 8) if 0x80 <= v < 0x100 else v for v in values]
        series = points.setdefault((channel, group), {})
        gaps[channel, group] = max(8, interval, gaps.get((channel, group), 0))
        for i, value in enumerate(values):
            if ts + i * interval <= end and len(series) < MAX_SAMPLES:
                series[ts + i * interval] = value

    def place(ts, lat, lon):
        if (draft.start <= ts <= end and abs(lat) <= 900_000_000 and abs(lon) <= 1_800_000_000 and (lat or lon)
                and len(track) < MAX_SAMPLES):
            track[ts] = (lat / 1e7, lon / 1e7)

    for channel in (POSITION, TIMED_POSITION):
        longitudes, latitudes = segments.get((channel, 0), []), segments.get((channel, 1), [])
        times = segments.get((channel, 2), []) if channel == TIMED_POSITION else []
        for n, (ts, interval, values) in enumerate(longitudes[:len(latitudes)]):
            stamps = times[n][2] if n < len(times) else None
            if len(latitudes[n][2]) != len(values) or channel == TIMED_POSITION and len(stamps or ()) != len(values):
                continue
            for i, (longitude, latitude) in enumerate(zip(values, latitudes[n][2])):
                at = stamps[i] + MOBILE_EPOCH if stamps else ts + i * interval
                place(at, _signed(latitude, 32), _signed(longitude, 32))
    fix = None
    for body in draft.track:
        if len(body) == 15:  # u32 time, i32 longitude, i32 latitude, seconds between the steps that follow.
            ts, lon, lat = struct.unpack_from("<Iii", body)
            fix = [ts + MOBILE_EPOCH, lon, lat, body[12]] if body[12] else None
        elif not body:
            fix = None
            continue
        elif fix:  # Two zigzag 12-bit steps: longitude in the low bits, latitude in the high ones.
            step = int.from_bytes(body, "little")
            fix[0] += fix[3]
            fix[1] += -(step >> 1 & 0x7FF) - 1 if step & 1 else step >> 1 & 0x7FF
            fix[2] += -(step >> 13) - 1 if step >> 12 & 1 else step >> 13
        if fix:
            place(fix[0], fix[2], fix[1])
    return points, gaps, track


def _fits(summary, layout, seconds, rates):
    """Whether a summary read with a layout agrees with the timer the pauses give and with the heart-rate samples."""
    _, timer, _, heart = layout
    return (len(summary) >= SIZES[layout] and bool(rates) and abs(_u32(summary, timer) / 100 - seconds) <= 2
            and abs(summary[heart] - sum(rates) / len(rates)) <= 1.5 and summary[heart + 1] == max(rates))


def _totals(summary, layout, sport, draft, out, stats):
    """A listed sport's other summary values. Times and distances are centiseconds and centimetres, speeds are
    m/s x 360 and a run's paces are seconds per km (a swim's per 100 m)."""
    if layout is SNOW:  # u32 @8 is the time spent riding down, u16 @12 the number of runs.
        riding = _u32(summary, 8) / 100
        out["descent"] = _u16(summary, 32)
        stats.update(avg_speed=out["distance"] / riding if out["distance"] and riding else None,
                     max_speed=_u16(summary, 20) / 360, descent=out["descent"], runs=_u16(summary, 12),
                     min_hr=_some(summary[28]))
    elif layout is ROPE:
        out["cadence"] = _some(_u16(summary, 34))  # Rope turns per minute.
        stats.update(jumps=_u16(summary, 26), longest_streak=_u16(summary, 30), min_hr=_some(summary[16]))
    elif sport in SWIMS:  # A swim keeps strokes where a run keeps climb and steps; its pace leaves rests out.
        pace, best = _u16(summary, 14), _u16(summary, 16)
        out["cadence"] = _some(summary[35])  # Strokes per minute.
        stats.update(avg_speed=100 / pace if pace else stats.get("avg_speed"), max_speed=100 / best if best else None,
                     strokes=_u16(summary, 26), max_cadence=_some(summary[34]), min_hr=_some(summary[24]),
                     pool_length=_some(draft.pool / 100) if sport == POOL else None)
    else:
        best = _u16(summary, 16)
        fastest = 1000 / best if best and sport in RUNS else best / 360 if best and sport == HIKE else None
        out.update(ascent=_u16(summary, 26), descent=_u16(summary, 28), power=_some(_u16(summary, 45)),
                   cadence=_some(summary[36]) if sport in RUNS else None)
        stats.update(max_speed=fastest, descent=out["descent"], min_hr=_some(summary[24]),
                     avg_temp=_some(_signed(summary[25], 8)), strides=_some(_u16(summary, 39) // 2),
                     step_length=_some(summary[43] * 10), max_cadence=_some(summary[37]) if sport in RUNS else None)


def _laps(draft, sport, scale):
    """Run laps as the watch closed them; bytes 14-17 hold the time paused inside the lap."""
    laps = []
    for index in sorted(draft.laps)[:MAX_LAPS]:
        lap = draft.laps[index]
        end, timer, metres = _u32(lap, 0) + MOBILE_EPOCH, _u32(lap, 6) / 100, _u32(lap, 10) / 100 * scale
        paused, best = _u32(lap, 14) / 100, _u16(lap, 24)
        if not draft.start <= end <= draft.start + MAX_ACTIVITY:
            continue
        power = draft.lap_power.get(index)
        fastest = 1000 / best * scale if best and sport in RUNS else best / 360 if best and sport == HIKE else None
        laps.append({"start": max(0., round(end - timer - paused - draft.start, 2)), "seconds": timer,
                     "distance": metres, "avg_hr": _some(lap[26]), "max_hr": _some(lap[27]),
                     "speed": metres / timer if timer else None, "max_speed": fastest,
                     "cadence": _some(lap[35]) if sport in RUNS else None,
                     "power": _some(_u16(power, 2)) if power else None,
                     "ascent": _u16(lap, 31), "descent": _u16(lap, 33)})
    return laps


def _swim_laps(draft, sport):
    """Pool laps are the watch's intervals and rests; open-water laps are every lap record. Lengths are not listed."""
    kinds = SWIM_RESTS | SWIM_INTERVALS | ({0} if sport == OPEN_WATER else set())
    order = (lambda item: item[0][2:]) if sport == OPEN_WATER else (lambda item: item[0][1:])
    laps = []
    for (kind, _, end, ms), lap in sorted(draft.swim.items(), key=order):
        if kind not in kinds or not draft.start <= end <= draft.start + MAX_ACTIVITY or len(laps) >= MAX_LAPS:
            continue
        timer, metres, paused = _u32(lap, 6) / 100, _u32(lap, 10) / 100, _u32(lap, 14) / 100
        pace, best, swum = _u16(lap, 22), _u16(lap, 24), kind not in SWIM_RESTS and metres > 0
        laps.append({"start": max(0., round(end + min(ms, 999) / 1000 - timer - paused - draft.start, 2)),
                     "seconds": timer, "distance": metres, "avg_hr": _some(lap[26]), "max_hr": _some(lap[27]),
                     "speed": 100 / pace if swum and pace else None, "max_speed": 100 / best if swum and best else None,
                     "cadence": _some(_u16(lap, 34)) if swum else None})
    return laps


def _activity(draft):
    """One activity for `decode`, or None when its times cannot be an activity."""
    stop, summary = draft.stop(), draft.summary
    if draft.saved and draft.saved[4] != KEPT:
        return None  # Started and thrown away on the watch: COROS keeps no such activity either.
    complete = bool(stop and (summary or draft.totals or draft.saved))
    start = draft.start + (draft.ms or 0) / 1000
    events = [ts for ts, _ in draft.pauses[-1:] + draft.resumes[-1:]]
    end = stop[0] if stop else max([draft.start, draft.last or 0] + events)
    if draft.implausible() or end > draft.start + MAX_ACTIVITY:
        return None
    sport = _sport(draft.sport)

    # Timer windows: start to pause, then resume (+1 s: the watch resumes within that second) to the next pause.
    # A file that begins mid-activity has lost the earlier pauses, so its first window opens at its first sample.
    windows, seconds = [], 0.
    opened = (draft.start, start) if draft.whole else (draft.first, draft.first) if draft.first else None
    for i, (ts, ms) in enumerate(draft.pauses):
        if opened and ts >= opened[0]:
            windows.append((opened[0], ts))
            seconds += ts + ms / 1000 - opened[1]
        resume = draft.resumes[i] if i < len(draft.resumes) else None
        opened = (resume[0] + 1, resume[0] + resume[1] / 1000) if resume else None
    if opened and not stop and end >= opened[0]:
        windows.append((opened[0], end))
        seconds += max(0, end - opened[1])

    points, gaps, track = _samples(draft, end)
    rates = [value for value in points.get((HEART, 0), {}).values() if value]
    elapsed = max(0., round(end + (stop[1] / 1000 if stop else 0) - start, 2))
    out = {"start": draft.start, "end": end, "sport": NAMES.get(sport, "Workout"), "device_sport": draft.sport,
           "seconds": round(seconds, 2), "elapsed": elapsed, "distance": None, "avg_hr": None, "max_hr": None,
           "kcal": None, "ascent": None, "descent": None, "cadence": None, "power": None}
    stats, scale, listed, layout = {}, 1, LAYOUTS.get(sport), None
    if not (complete and summary):
        pass
    elif listed:
        layout = listed if sport not in ASSUMED or _fits(summary, listed, seconds, rates) else None
    else:
        layout = next((shape for shape in (RUN, SNOW, ROPE) if _fits(summary, shape, seconds, rates)), None)
    if layout and len(summary) >= SIZES[layout]:
        distance, timer, energy, heart = layout
        out.update(seconds=_u32(summary, timer) / 100, kcal=round(_u32(summary, energy) / 1000),
                   avg_hr=_some(summary[heart]), max_hr=_some(summary[heart + 1]),
                   distance=_some(_u32(summary, distance) / 100) if distance is not None else None)
        # An indoor run's save record carries the distance the runner corrected it to; samples and laps follow it.
        if sport == INDOOR_RUN and out["distance"] and draft.saved and _u32(draft.saved, 10):
            scale = _u32(draft.saved, 10) / 100 / out["distance"]
            out["distance"] *= scale
        if out["distance"] and out["seconds"]:
            stats["avg_speed"] = out["distance"] / out["seconds"]
        if listed:
            _totals(summary, layout, sport, draft, out, stats)
            if stats.get("max_speed") and sport in RUNS:
                stats["max_speed"] *= scale
    else:  # No summary this code can read: what the pauses and samples give, and nothing else.
        metres = points.get((DISTANCE, 0))
        out.update(avg_hr=sum(rates) // len(rates) if rates else None, max_hr=max(rates, default=None),
                   distance=_some(max(metres.values())) if metres else None)
        layout, whole = None, draft.totals or {}
        if (complete and rates and abs(whole.get(TOTAL_TIMER, 0) / 1000 - seconds) <= 2
                and abs(whole.get(TOTAL_HEART, 0) - sum(rates) / len(rates)) <= 1.5):
            # The message agrees with the pauses and the heart-rate samples, so its other totals are believed.
            out.update(seconds=whole[TOTAL_TIMER] / 1000, avg_hr=whole[TOTAL_HEART],
                       max_hr=_some(whole.get(TOTAL_HIGHEST)) or out["max_hr"],
                       distance=_some(whole.get(TOTAL_DISTANCE, 0) / 100) or out["distance"],
                       kcal=round(whole[TOTAL_ENERGY] / 1000) if TOTAL_ENERGY in whole else None)
            stats["min_hr"] = _some(whole.get(TOTAL_LOWEST))
            if out["distance"] and out["seconds"]:
                stats["avg_speed"] = out["distance"] / out["seconds"]
    # One sample is made per second of the windows, so they must agree with the timer.
    timer = out["seconds"]
    if sum(to - since + 1 for since, to in windows) > min(MAX_ACTIVITY, max(timer * 4, timer + WINDOW_SLACK)):
        return None

    laps = []
    if RUN in (listed, layout):  # Lap records stand on their own, so an unfinished activity lists the laps so far.
        laps = _swim_laps(draft, sport) if sport in SWIMS else _laps(draft, sport, scale)
        if not listed and abs(sum(lap["seconds"] for lap in laps) - out["seconds"]) > 2:
            laps = []  # Another sport's lap writer.
        if listed and sport not in SWIMS:
            peaks = [_u16(draft.lap_power[index], 4) for index in draft.laps if index in draft.lap_power]
            stats["max_power"] = _some(max(peaks, default=0))
    if draft.training:  # The watch's own analysis: load points by intensity, and training effect x 10.
        info = draft.training
        stats.update(training_load=_u16(info, 5) + _u16(info, 7) + _u16(info, 9), aerobic_te=info[12] / 10,
                     anaerobic_te=info[13] / 10, vo2max=_some(info[0x27]))
    for name, group, divisor in (("ground_contact", GROUND, 1), ("vertical_oscillation", HEIGHT, 1),
                                 ("vertical_ratio", RATIO, 10)):
        measured = [value for value in points.get((DYNAMICS, group), {}).values() if value > 0]
        if measured:  # As COROS reports them: the floored mean of the samples that have a value.
            stats[name] = sum(measured) // len(measured) / divisor
    # The wrist cannot tell the feet apart, so this group is only written with a pod worn at the waist.
    sides = [share for share in map(left_share, points.get((DYNAMICS, BALANCE), {}).values()) if share]
    if sides:
        stats["balance"] = round(sum(sides) / len(sides), 1)
    warmth = list(points.get((TEMPERATURE, 0), {}).values())
    if warmth and stats.get("avg_temp") is None:  # A pod's thermometer, where the watch has none of its own.
        stats.update(avg_temp=round(sum(warmth) / len(warmth), 1), max_temp=max(warmth))
    stats["elapsed"] = elapsed

    lookup = lambda channel, fill, group=0: _filler(points.get((channel, group), {}),
                                                    gaps.get((channel, group), 8), fill)
    groups = (GROUND, HEIGHT, RATIO, BALANCE)
    form = [lookup(DYNAMICS, "nearest", group) for group in groups if any((DYNAMICS, g) in points for g in groups)]
    heart, distance, speed = lookup(HEART, "mean"), lookup(DISTANCE, "linear"), lookup(SPEED, "linear")
    power, cadence, temperature = lookup(POWER, "mean"), lookup(CADENCE, "mean"), lookup(TEMPERATURE, "nearest")
    latitude = _filler({ts: place[0] for ts, place in track.items()}, 8, "linear")
    longitude = _filler({ts: place[1] for ts, place in track.items()}, 8, "linear")
    # A run's summary holds the correction to its barometric altitude, so an unfinished run has no altitude yet.
    altitude, lift = lookup(ALTITUDE, "mean"), 0
    if listed is RUN and sport not in SWIMS:
        lift = _signed(_u16(summary, 30), 16) if layout else None
    steps = sport in RUNS or sport in SWIMS
    samples = []
    for n, (since, to) in enumerate(windows):
        resumed = n > 0
        for ts in range(since, to + 1):
            if len(samples) >= MAX_SAMPLES:
                break
            height, metres, pace = altitude(ts) if lift is not None else None, distance(ts), speed(ts)
            row = [ts - draft.start, _some(heart(ts)), None if height is None else height + lift, latitude(ts),
                   longitude(ts), None if metres is None else metres * scale,
                   None if pace is None else pace * scale / 360, power(ts), not resumed, None,
                   cadence(ts) if steps else None, temperature(ts)]
            if form:  # Ground contact ms, vertical oscillation mm, vertical ratio %, balance % left.
                ground, height, ratio, side = (read(ts) or None for read in form)
                row += [ground, height, ratio / 10 if ratio else None, left_share(side)]
            if any(value is not None for value in row[1:8] + row[10:]):
                samples.append(row)  # The first point after a pause is not moving: the gap before it was paused.
                resumed = False
    out.update(stats={key: value for key, value in stats.items() if value is not None}, samples=samples,
               complete=complete, laps=[{key: value for key, value in lap.items() if value is not None} for lap in laps],
               offset=draft.offset, end_offset=draft.end_offset)
    if not draft.whole:
        out["partial"] = True  # The file begins after this activity's start: its first samples and laps are missing.
    return out


def decode(data):
    """Activities in a sport-record file, oldest first. Never raises on malformed input."""
    try:
        drafts = _drafts(bytes(data))
    except BAD:
        return []
    # Newest first within the file's budget of activity time, which bounds the work a forged file can cost.
    # A damaged stop time is set aside without using the budget, so it cannot hide the activities before it.
    budget, chosen = MAX_FILE_SECONDS, set()
    for draft in reversed(drafts):
        if draft.implausible():
            continue
        span = (draft.stop() or (draft.last or draft.start,))[0] - draft.start
        if span > budget:
            break
        budget -= span
        chosen.add(id(draft))
    activities, last_end = [], 0
    for draft in drafts:
        if id(draft) not in chosen or draft.start < last_end:  # One starting inside another is damaged or forged.
            continue
        try:
            activity = _activity(draft)
        except BAD:
            continue
        if activity:
            activities.append(activity)
            last_end = activity["end"]
    return activities
