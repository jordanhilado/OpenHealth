"""Deterministic, synthetic example. Never inserted into a user's database."""

import math
from datetime import date, timedelta
from random import Random

from .model import DEFAULTS


def sample(end):
    p = DEFAULTS | {"name": "Alex", "focus": "Build my running base and keep a steady sleep schedule."}
    random = Random(29)
    rows = []
    end = date.fromisoformat(end)
    p["birth_date"] = f"{end.year - 36}-01-01"

    def add(offset, kind, **fields):
        row = {"kind": kind, "id": f"demo-{len(rows)}", "day": (end - timedelta(days=offset)).isoformat(),
               "source": "Sample", "file": None, "updated": "", **fields}
        rows.append(row)
        return row

    for i in range(180):
        sleep = random.randrange(368, 535)
        rhr = random.randrange(48, 59)
        hrv = round(60 + 7 * math.cos(i / 4) + random.uniform(-9, 8))
        if i < 14:
            hrv = [68, 62, 66, 60, 54, 61, 58, 65, 57, 52, 58, 55, 60, 51][i]
        deep, rem = round(sleep * random.uniform(.13, .22)), round(sleep * random.uniform(.2, .28))
        day = add(i, "daily", sleep=sleep, rhr=rhr, hrv=hrv, hr=random.randrange(62, 85),
                  sleep_score=min(99, round(sleep / 5)), recovery=random.randrange(47, 96),
                  steps=random.randrange(4200, 15400), stress=random.randrange(17, 56),
                  kcal=random.randrange(330, 860), respiration=round(random.uniform(12.2, 15.8), 1),
                  spo2=random.randrange(96, 100), vo2=round(49 - .02 * i, 1), rem=rem, deep=deep,
                  light=sleep - deep - rem, awake=random.randrange(12, 46), weight=round(69 + random.random(), 1))
        if i == 0:
            day.update(sleep=468, rhr=52, hr=71, steps=8432, kcal=584, recovery=86, sleep_score=93,
                       deep=94, light=262, rem=112, awake=21, stress=24, respiration=14.2, spo2=98)
        day["sleep_hr_min"] = day["rhr"] - 5 - i % 4
        weights = [0, 0, 0, 0, 0, 0, 3, 26, 15, 5, 3, 4, 9, 5, 2, 5, 3, 11, 5, 2, 1, 1, 0, 0]
        hours = [int(day["steps"] * w / sum(weights)) for w in weights]
        hours[7] += day["steps"] - sum(hours)
        day["step_hours"] = hours
        if i % 7 in (0, 1, 3, 5, 6):
            sport, title, duration, km, hr = {
                0: ("Running", "Morning run", 45, 8.24, 148),
                1: ("Strength", "Full body strength", 48, None, 117),
                3: ("Cycling", "Afternoon ride", 76, 28.6, 141),
                5: ("Running", "Long run", 70, 12.3, 143),
                6: ("Walking", "Evening walk", 34, 2.9, 91),
            }[i % 7]
            minutes = duration if i < 7 else max(20, duration + random.randrange(-18, 15))
            extra = {"distance": round(km * minutes / duration, 2)} if km else {
                "blocks": [{"label": "Squat", "sets": 3, "reps": 8, "kg": 45 + i % 9}]}
            add(i, "activity", sport=sport, title=title, duration=minutes, time="07:15:00" if i % 7 != 3 else "14:30:00",
                avg_hr=hr, kcal=round(minutes * 9.7), effort=6 if i % 7 != 6 else 2, **extra)
        if i < 14 and i != 2:
            add(i, "journal", mood=(4, 3, 5, 4, 2, 4, 3)[i % 7], note=(
                "Clear head after the morning session.", "Tired after a short night. Kept the day simple.",
                "Good long run and an easy evening.", "Steady day.")[i % 4])
    steps = [{"label": "Warm-up", "minutes": 5}, {"label": "Easy pace", "minutes": 25},
             {"label": "Cool down", "minutes": 5}]
    add(7, "routine", title="Easy aerobic run", sport="Running", blocks=steps)
    for i in (5, 2, 0, -2, -4, -6):
        add(i, "scheduled", title="Easy aerobic run", sport="Running", duration=35, done=i >= 0,
            plan="10K base", blocks=steps)
    for offset, val in ((79, 5.2), (12, 5.1)):
        add(offset, "lab", title="HbA1c", value=val, unit="%", low=4, high=5.6)
        add(offset, "panel", age=36, albumin=44, creatinine=77, glucose=val, crp=.09,
            lymph=30, mcv=90, rdw=13 + offset / 120, alp=63, wbc=5.9)
    recorded = {a["day"]: a for a in rows if a["kind"] == "activity" and a["sport"] == "Running"}
    for i in range(680):
        if i % 7 not in (0, 2, 4, 5):
            continue
        session = recorded.get((end - timedelta(days=i)).isoformat())
        terrain = "treadmill" if i % 23 == 2 else "trail" if i % 9 == 4 else "road"
        race = i % 77 == 5
        steady = race or i % 11 != 4
        minutes = session["duration"] if session else random.randint(64, 115) if i % 7 == 5 else random.randint(28, 66)
        hr = session["avg_hr"] if session else random.randint(135, 173)
        pace = 497 + .17 * i + 13 * math.sin(i / 28) + random.gauss(0, 15 if steady else 42)
        gap = 1609.34 / pace * (hr - 86) / 64
        raw = gap * {"road": .985, "trail": .89, "treadmill": 1}[terrain]
        if not session:
            name = "Club race" if race else "Intervals" if not steady else "Long run" if minutes > 60 else "Easy run"
            session = add(i, "activity", sport="Running", title=name, duration=minutes,
                          distance=round(raw * minutes * .06, 2), time="08:00:00", avg_hr=hr, effort=8 if race else 5)
        session.update(raw_mps=round(raw, 4), gap_mps=round(gap, 4), steady_hr=hr, run_type=terrain, max_hr=min(198, hr + 16),
                       steady=steady, race=race, outlier=i % 89 == 2, steady_min=minutes - 5, gap_basis="sample",
                       power=round(70 * raw), power20=round(76 * raw), elevation=random.randint(10, 210),
                       cadence=random.randint(156, 180))
        # Running form from its own generator, so the figures above stay as they were. A pod joins 45 days back.
        gait = Random(i)
        step = raw * 60 / session["cadence"] * 1000
        bounce = round(gait.gauss(93 - 4 * (raw - 3), 4))
        session["stats"] = {"step_length": round(step), "vertical_oscillation": bounce,
                            "ground_contact": round(gait.gauss(262 - 26 * (raw - 2.6) + .03 * i, 6)),
                            "vertical_ratio": round(bounce / step * 100, 1)}
        if i < 45:
            session["stats"].update(balance=round(gait.gauss(50.4, .35), 1), avg_temp=round(gait.gauss(14, 4)))
        if minutes >= 60:
            session["drift_pct"] = round(random.gauss(2 + math.sin(i / 26), 3.4), 2)
    for a in rows:
        if a.get("sport") == "Cycling":
            a.update(power=172, power20=223, elevation=195, cadence=83, max_hr=165)
    for i, km, seconds in ((330, 5, 1432), (272, 10, 2982), (188, 21.0975, 6470), (97, 10, 2800), (32, 5, 1311)):
        add(i, "race_result", title=f"Sample {km:g} km", distance=km, seconds=seconds)
    return p, rows
