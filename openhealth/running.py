"""Reduce full-resolution training streams before generating the small map preview."""

import math
import re
from bisect import bisect_left, bisect_right
from collections import deque

from .model import BEST_DISTANCES, Problem, number

MILE = 1609.34


def run_type(sport, title=""):
    sport = sport.lower().replace("_", " ")
    if not any(k in sport for k in ("run", "treadmill", "jogging")):
        return None
    label = (sport + " " + title).lower()
    if "treadmill" in label or "indoor run" in label or "virtualrun" in label:
        return "treadmill"
    return "trail" if "trail" in label else "road"


def cost_ratio(slope):
    # Minetti et al. (2002), running energy cost normalized to level terrain.
    i = max(-.45, min(.45, slope))
    return (((((155.4 * i - 30.4) * i - 43.3) * i + 46.3) * i + 19.5) * i + 3.6) / 3.6


def streams(data):
    if isinstance(data, list):
        data = {v["type"]: v["data"] for v in data if isinstance(v, dict)}
    if not isinstance(data, dict):
        raise Problem("Expected an activity stream object.")
    series = {k: (v.get("data") if isinstance(v, dict) else v) for k, v in data.items()}
    times = series.get("time")
    if not isinstance(times, list) or not 2 <= len(times) <= 300000:
        raise Problem("A time stream of 2 to 300,000 samples is required.")
    for k in ("heartrate", "altitude", "latlng", "distance", "velocity_smooth", "watts", "moving", "grade_smooth"):
        if k in series and (not isinstance(series[k], list) or len(series[k]) != len(times)):
            raise Problem(f"Stream {k} must align with the time samples.")
    points = []
    for n, t in enumerate(times):
        def sample(key, lower=0, upper=1e8):
            v = series[key][n] if key in series else None
            return None if v is None else number(v, key, lower, upper)
        xy = series["latlng"][n] if "latlng" in series else None
        if xy is not None and (not isinstance(xy, list) or len(xy) != 2):
            raise Problem("Expected a pair of coordinates in latlng.")
        moving = series["moving"][n] if "moving" in series else True
        if not isinstance(moving, bool):
            raise Problem("Moving flags must be booleans.")
        sec = number(t, "Elapsed seconds", 0, 1e7)
        if points and sec <= points[-1][0]:
            raise Problem("Time stream must increase strictly.")
        points.append([sec, sample("heartrate", 0, 300), sample("altitude", -1000, 12000),
                       *(xy or [None, None]), sample("distance"), sample("velocity_smooth", 0, 200),
                       sample("watts", 0, 10000), moving, sample("grade_smooth", -200, 200)])
    return points


def power_summary(samples):
    # Weight each interval by elapsed time; never bridge a pause, dropout or a missing watt reading.
    powers = []
    for prev, point in zip(samples, samples[1:]):
        dt, watts = point[0] - prev[0], point[7]
        if not 0 < dt <= 30 or watts is None or point[8] is False:
            powers.append(None)
        else:
            powers.append((dt, watts))
    values = [v for v in powers if v is not None]
    if not values:
        return {}
    out = {"power": sum(t * w for t, w in values) / sum(t for t, _ in values)}
    for window in (30, 1200):
        queue = deque()
        energy = elapsed = fourth = weight = best = 0
        for value in powers:
            if value is None:
                queue.clear()
                elapsed = energy = 0
                continue
            dt, w = value
            elapsed += dt
            energy += dt * w
            queue.append((dt, w))
            while elapsed > window and queue:
                length, start_w = queue.popleft()
                remove = min(length, elapsed - window)
                elapsed -= remove
                energy -= start_w * remove
                if length > remove:
                    queue.appendleft((length - remove, start_w))
            if elapsed >= window - 1e-7:
                mean = energy / window
                best = max(best, mean)
                fourth += dt * mean**4
                weight += dt
        if window == 30 and weight:
            out["weighted_power"] = (fourth / weight)**.25
        if window == 1200 and best > 0:
            out["power20"] = best
    return out


def drift(intervals, duration):
    halves = [[0., 0.], [0., 0.]]
    elapsed = 0
    for dt, _, speed, hr in intervals:
        before = min(dt, max(0, duration / 2 - elapsed))
        for (part, fraction) in zip(halves, (before, dt - before)):
            part[0] += speed * fraction
            part[1] += hr * fraction
        elapsed += dt
    (d1, beats1), (d2, beats2) = halves
    return 100 * (1 - (d2 / beats2) / (d1 / beats1))


def best_efforts(samples, segments):
    """Fastest uninterrupted distance windows, including the warm-up and any time stopped."""
    best = {}

    def evaluate(times, distances):
        # For a piecewise-linear track one end of a fastest window is a sample boundary.
        for length in BEST_DISTANCES:
            if distances[-1] < length:
                break
            fastest = best.get(str(length), math.inf)
            for i, d in enumerate(distances):
                if d >= length:
                    left = bisect_right(distances, d - length, 0, i) - 1
                    fraction = (d - length - distances[left]) / (distances[left + 1] - distances[left])
                    fastest = min(fastest, times[i] - times[left] - fraction * (times[left + 1] - times[left]))
                if d + length <= distances[-1]:
                    right = bisect_left(distances, d + length, i + 1)
                    fraction = (distances[right] - d - length) / (distances[right] - distances[right - 1])
                    fastest = min(fastest, times[right] - times[i] - fraction * (times[right] - times[right - 1]))
            if fastest > 0:
                best[str(length)] = round(fastest, 3)

    times, distances = [samples[0][0]], [0.]
    for i, (dt, v) in enumerate(segments, 1):
        t = samples[i][0]
        if not 0 < dt <= 30:
            evaluate(times, distances)
            times, distances = [t], [0.]
            continue
        times.append(t)
        distances.append(distances[-1] + dt * v)
    evaluate(times, distances)
    return best


def analyze(samples, terrain, adjusted_distance=None):
    """Samples: elapsed s, HR, altitude m, lat, lon, distance m, speed m/s, watts, moving, grade %. A file or a
    watch may add cadence, temperature °C, ground contact ms, vertical oscillation mm, vertical ratio %, balance."""
    if len(samples) < 2:
        return {}
    out = power_summary(samples) if any(p[7] is not None for p in samples) else {}
    if not terrain:
        return out
    out["run_type"] = terrain
    segments, metres = [], [0.]
    for prev, point in zip(samples, samples[1:]):
        dt = point[0] - prev[0]
        v = point[6]
        if v is None and prev[5] is not None and point[5] is not None and dt > 0:
            v = (point[5] - prev[5]) / dt
        if v is None and all(x is not None for x in (*point[3:5], *prev[3:5])) and dt > 0:
            v = haversine(prev[3:5], point[3:5]) * 1000 / dt
        if not 0 < dt <= 30 or not v or not 0 < v <= 12 or point[8] is False:
            v = 0
        metres.append(metres[-1] + max(0, dt) * v)
        segments.append((dt, v))
    if metres[-1] > 0:
        out["distance"] = metres[-1] / 1000
        out["best_efforts"] = best_efforts(samples, segments)
    intervals = []
    adjusted = 0.
    graded = False
    for j, (dt, v) in enumerate(segments, 1):
        if not v:
            continue
        t, hr = samples[j][:2]
        slope = 0
        if terrain != "treadmill":
            if samples[j][9] is not None:
                slope = samples[j][9] / 100
                graded = True
            else:
                left = max(0, bisect_right(metres, metres[j] - 25) - 1)
                right = min(len(metres) - 1, bisect_left(metres, metres[j] + 25))
                a, b = samples[left][2], samples[right][2]
                span = metres[right] - metres[left]
                if a is not None and b is not None and span >= 15:
                    slope = (b - a) / span
                    graded = True
        gap = v * cost_ratio(slope)
        adjusted += dt * gap
        usable = min(dt, t - 300)
        if usable > 0 and v >= 2 and hr is not None and 40 <= hr <= 240:
            intervals.append((usable, v, gap, hr))
    seconds = sum(r[0] for r in intervals)
    out["steady_min"] = seconds / 60
    if seconds < 480:
        return out
    basis = "treadmill" if terrain == "treadmill" else "Minetti" if graded else "flat"
    if terrain != "treadmill" and adjusted_distance and adjusted:
        ratio = number(adjusted_distance, "Grade-adjusted meters", .001, 1e8) / adjusted
        intervals = [(dt, v, gap * ratio, hr) for dt, v, gap, hr in intervals]
        basis = "distance-matched"
    raw, gap, hr = [sum(r[0] * r[k] for r in intervals) / seconds for k in (1, 2, 3)]
    cv = math.sqrt(sum(dt * (v - gap)**2 for dt, _, v, _ in intervals) / seconds) / gap
    out.update(raw_mps=raw, gap_mps=gap, steady_hr=hr, speed_cv=cv, steady=cv <= .16, gap_basis=basis)
    if seconds >= 3300:
        out["drift_pct"] = drift(intervals, seconds)
    return out


def haversine(a, b):
    p, q = math.radians(a[0]), math.radians(b[0])
    h = math.sin((q - p) / 2)**2 + math.cos(p) * math.cos(q) * math.sin(math.radians(a[1] - b[1]) / 2)**2
    return 12742 * math.asin(math.sqrt(min(1, h)))


def enrich(row, samples, adjusted_distance=None):
    terrain = row.get("run_type") or run_type(row["sport"], row.get("title") or "")
    result = analyze(samples, terrain, adjusted_distance)
    for key, value in result.items():
        if row.get(key) is None:
            row[key] = value
    if not row.get("avg_hr"):
        rates = [pt[1] for pt in samples if pt[1] and 1 <= pt[1] <= 300]
        if rates:
            row["avg_hr"] = sum(rates) / len(rates)
            row.setdefault("max_hr", max(rates))
    stride = max(1, math.ceil(len(samples) / 999))
    # Preview: [seconds, hr, altitude, lat, lon, distance m, speed m/s, power, cadence], and for a recording with
    # them [temperature °C, ground contact ms, vertical oscillation mm, vertical ratio %, balance % left].
    extras = 6 if any(v is not None for p in samples for v in p[11:16]) else 1
    point = lambda p: [*p[:8], *[None] * (8 - len(p[:8])), *p[10:10 + extras], *[None] * (extras - len(p[10:10 + extras]))]
    row["trace"] = [point(p) for p in samples[::stride]]
    if row["trace"] and row["trace"][-1] != point(samples[-1]):
        row["trace"].append(point(samples[-1]))


def metadata(row):
    title = str(row.get("title") or "")
    sport = str(row.get("sport") or "")
    terrain = run_type(sport, title)
    if terrain:
        row.setdefault("run_type", terrain)
        row.setdefault("race", bool(re.search(r"\b(race|marathon|half marathon|ultramarathon)\b", title, re.I)))
    return row
