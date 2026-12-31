import io
import json
import struct
import tempfile
import unittest
from datetime import UTC, datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

from fitdecode.utils import compute_crc

from openhealth import coros, ingest, insights, store

EPOCH = datetime(1989, 12, 31, tzinfo=UTC)
START = int((datetime(2026, 4, 12, 5, 30, tzinfo=UTC) - EPOCH).total_seconds())
SEMI = 2**31 / 180


def message(local, number, fields, rows):
    """One FIT definition plus its data rows. fields: (field number, size, base type, struct code)."""
    out = struct.pack("<BBBHB", 0x40 | local, 0, 0, number, len(fields))
    out += b"".join(bytes([n, size, base]) for n, size, base, _ in fields)
    code = "<B" + "".join(f[3] for f in fields)
    for row in rows:
        out += struct.pack(code, local, *row)
    return out


def fit_file(form=False):
    # Synthetic track: six samples 10 s apart, 30 m each, around a made-up coordinate. `form` adds what a pod at the
    # waist records, by field number: ground contact, vertical oscillation and ratio, balance, step length.
    extra = lambda numbers: [(n, 2, 0x84, "H") for n in numbers] if form else []
    more = lambda *values: values if form else ()
    records = message(0, 20, [(253, 4, 0x86, "I"), (0, 4, 0x85, "i"), (1, 4, 0x85, "i"), (3, 1, 0x02, "B"),
                              (5, 4, 0x86, "I"), (6, 2, 0x84, "H"), (4, 1, 0x02, "B"), *extra((41, 39, 83, 84))],
                      [(START + 10 * i, int((10 + i * .0003) * SEMI), int(20 * SEMI), 140 + i, 3000 * i, 3000, 85,
                        *more(2180 if i else 0, 890, 790, 4980)) for i in range(6)])
    laps = message(1, 19, [(253, 4, 0x86, "I"), (2, 4, 0x86, "I"), (8, 4, 0x86, "I"), (9, 4, 0x86, "I"),
                           (15, 1, 0x02, "B"), (17, 1, 0x02, "B"), *extra((79, 77, 118, 119, 120))],
                   [(START + 30, START, 30000, 9000, 141, 84, *more(2150, 880, 780, 5010, 12000)),
                    (START + 50, START + 30, 20000, 6000, 144, 86, *more(2210, 900, 800, 4950, 11800))])
    session = message(2, 18, [(253, 4, 0x86, "I"), (2, 4, 0x86, "I"), (5, 1, 0x00, "B"), (7, 4, 0x86, "I"),
                              (8, 4, 0x86, "I"), (9, 4, 0x86, "I"), (16, 1, 0x02, "B"), (18, 1, 0x02, "B"),
                              (23, 2, 0x84, "H"), (24, 1, 0x02, "B"), *extra((91, 89, 132, 133, 134))],
                      [(START + 50, START, 1, 55000, 50000, 15000, 142, 85, 5, 30, *more(2200, 900, 800, 4990, 11900))])
    payload = records + laps + session
    header = struct.pack("<BBHI4s", 14, 0x10, 100, len(payload), b".FIT")
    out = header + struct.pack("<H", compute_crc(header)) + payload
    return out + struct.pack("<H", compute_crc(out))


def reply(text):
    return {"content": [{"type": "text", "text": json.dumps(text)}]}


RECORDS = """Sport Records — 2026-04-12 to 2026-04-12 (1 records)
========================

1. Outdoor Run — 2026-04-12
   Location: Riverside Loop
   Time Window: startTimestamp=1776000000 | endTimestamp=1776002000
   Duration: 34:03 | Distance: 8.07 km
   LabelId: 1234567890 | SportType: 100"""
SUMMARY = """🏃 Outdoor Run Activity Details
========================================

Average Pace: 4:13 /km
Average Cadence: 175 spm
Elevation Gain / Loss: 8 m / 8 m
Aerobic TE: 2.6"""
LAPS = {"lapGroups": [
    {"type": 2, "laps": [{"lapIndex": 1, "distance": 160930, "time": 406.36, "avgPace": 253.0, "avgHr": 151,
                          "strideHeight": 94, "strideRatio": 69, "avgStrideLength": 137, "groundTime": 188,
                          "groundBalance": 502}]},
    {"type": -1, "laps": [{"lapIndex": 1, "distance": 806512, "time": 2042.72}]}]}
DETAIL = """Activity detail 1234567890 (Outdoor Run)
Devices: Example Watch
Gear: not available
Weather: 20.0 °C, humidity 36.0 %
Recovery heart rate: 173 → 118 bpm
  Seconds 1–4 (bpm): 173 170 165 160"""


class ActivityDetailTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        store.initialize(self.dir.name)
        self.db = store.connect(self.dir.name)
        self.addCleanup(self.db.close)

    def activities(self):
        return [store.item(r, private=True) for r in self.db.execute("SELECT * FROM entries WHERE kind='activity'")]

    def test_fit_keeps_track_laps_and_session_extras(self):
        with store.tracked(self.db, "Import") as run:
            ingest.read_fit(run, io.BytesIO(fit_file()), ZoneInfo("UTC"))
        [a] = self.activities()
        self.assertEqual(len(a["trace"][0]), 9)
        self.assertAlmostEqual(a["trace"][0][3], 10, places=4)
        self.assertEqual(a["trace"][-1][5], 150)  # metres
        self.assertEqual(a["trace"][0][8], 170)  # per-leg cadence doubled to steps per minute
        self.assertEqual(a["cadence"], 170)
        self.assertEqual([lap["distance"] for lap in a["laps"]], [90, 60])
        self.assertEqual(a["laps"][1]["start"], 30)
        self.assertEqual(a["stats"]["descent"], 5)
        self.assertEqual(a["stats"]["aerobic_te"], 3)
        self.assertEqual([lap["cadence"] for lap in a["laps"]], [168, 172])

    def test_fit_keeps_running_form(self):
        with store.tracked(self.db, "Import") as run:
            ingest.read_fit(run, io.BytesIO(fit_file(form=True)), ZoneInfo("UTC"))
        [a] = self.activities()
        stats = a["stats"]
        self.assertEqual([stats[k] for k in ("ground_contact", "vertical_oscillation", "vertical_ratio", "balance", "step_length")],
                         [220, 90, 8, 49.9, 1190])
        # The preview widens to temperature and form; a zero is a sensor with no reading yet.
        self.assertEqual(a["trace"][0][8:], [170, None, None, 89, 7.9, 49.8])
        self.assertEqual(a["trace"][-1][8:], [170, None, 218, 89, 7.9, 49.8])
        self.assertEqual({k: a["laps"][0][k] for k in ("ground_contact", "vertical_oscillation", "vertical_ratio", "balance", "stride")},
                         {"ground_contact": 215, "vertical_oscillation": 8.8, "vertical_ratio": 7.8, "balance": 50.1, "stride": 1.2})

    def test_balance_is_the_left_foot_share_or_nothing(self):
        from openhealth.model import Problem, clean, left_share
        self.assertEqual([left_share(v) for v in (49.8, 498, 5012, 0, 255, True, None, "50")],
                         [49.8, 49.8, 50.12, None, None, None, None, None])
        point = [0, 120, 10, None, None, 0, 3, None, 170]
        clean("activity", {"sport": "Run", "duration": 30, "trace": [point + [14, 218, 89, 7.9, 49.8]]})
        with self.assertRaises(Problem):
            clean("activity", {"sport": "Run", "duration": 30, "trace": [point + [14]]})

    def test_a_second_recording_fills_in_missing_stats(self):
        base = {"kind": "activity", "day": "2026-04-12", "sport": "Running", "time": "05:30:00", "duration": 30}
        rows = [base | {"id": "a", "source": "FIT", "gap_mps": 3, "stats": {"ground_contact": 220, "descent": 5}},
                base | {"id": "b", "source": "COROS Watch", "stats": {"ground_contact": 231, "balance": 49.8}}]
        _, items, duplicates = insights.summarize(rows, store.get(self.db, "profile"))
        [a] = [item for item in items if item["kind"] == "activity"]
        self.assertEqual(duplicates, 1)
        self.assertEqual((a["id"], a["stats"]), ("a", {"ground_contact": 220, "descent": 5, "balance": 49.8}))

    def test_an_unnamed_watch_workout_joins_the_named_copy(self):
        base = {"kind": "activity", "day": "2026-04-12", "duration": 200.5}
        watch = base | {"id": "a", "source": "COROS Watch", "sport": "Workout", "time": "10:15:00", "trace": [[0, 90, 1, None, None]]}
        golf = base | {"id": "b", "source": "COROS", "sport": "Golf", "time": "10:15:00"}
        profile = store.get(self.db, "profile")
        _, items, duplicates = insights.summarize([watch, golf], profile)
        self.assertEqual((duplicates, [(a["id"], a["sport"]) for a in items]), (1, [("a", "Golf")]))
        for other in ({"duration": 60}, {"time": "15:00:00"}):  # Another session that day stays its own.
            self.assertEqual(insights.summarize([watch, golf | other], profile)[2], 0)

    def test_export_file_links_to_its_coros_summary_by_id(self):
        with self.db:  # COROS dates it by local time where it was recorded, a day after the home-zone date
            store.save(self.db, "activity", "2026-04-13", "COROS",
                       {"sport": "Hike", "duration": 99, "coros_id": "481234567890123456"}, external="481234567890123456")
        with store.tracked(self.db, "Import") as run:
            ingest.read_fit(run, io.BytesIO(fit_file()), ZoneInfo("UTC"), name="481234567890123456.fit")
            ingest.read_fit(run, io.BytesIO(fit_file()), ZoneInfo("UTC"), name="481234567890123456.fit")
        fit = [a for a in self.activities() if a["source"] == "FIT"]
        self.assertEqual(len(fit), 1)
        self.assertEqual((fit[0]["day"], fit[0]["coros_id"], fit[0]["external"]), ("2026-04-13", "481234567890123456", "coros:481234567890123456"))
        coros_row = next(a for a in self.activities() if a["source"] == "COROS")
        self.assertTrue(insights.same_session(fit[0], coros_row))

    def test_parses_coros_replies(self):
        self.assertEqual(coros.find_record(RECORDS, "1234567890"),
                         {"sport_type": 100, "location": "Riverside Loop", "start": 1776000000})
        self.assertIn(["Average Pace", "4:13 /km"], coros.label_lines(SUMMARY))
        [lap] = coros.coros_laps(LAPS)
        self.assertEqual(lap["distance"], 1609.3)
        self.assertAlmostEqual(lap["vertical_oscillation"], 9.4)
        self.assertAlmostEqual(lap["vertical_ratio"], 6.9)
        self.assertAlmostEqual(lap["stride"], 1.37)
        self.assertEqual(lap["balance"], 50.2)

    def test_detail_is_fetched_once_and_cached(self):
        with self.db:
            store.save(self.db, "activity", "2026-04-12", "COROS", {"sport": "Outdoor Run", "duration": 34},
                       external="1234567890")
        replies = {"querySportRecords": reply(RECORDS), "queryActivitySummary": reply(SUMMARY),
                   "queryActivityLapData": reply(json.dumps(LAPS)), "queryActivityDetail": reply(DETAIL)}
        calls = []

        def call(_, name, args):
            calls.append((name, args))
            return replies[name]
        [a] = self.activities()
        with patch.object(coros.Client, "__init__", lambda *_: None), patch.object(coros.Client, "call", call):
            first = coros.activity_detail(self.db, None, coros.coros_entry(self.db, a["id"]))
            again = coros.activity_detail(self.db, None, coros.coros_entry(self.db, a["id"]))
        self.assertEqual(len(calls), 4)
        self.assertEqual(first, again)
        self.assertEqual(calls[1][1], {"labelId": "1234567890", "sportType": 100})
        self.assertEqual(first["location"], "Riverside Loop")
        self.assertEqual(first["recovery"], [173, 170, 165, 160])
        self.assertIn(["Weather", "20.0 °C, humidity 36.0 %"], first["info"])
        self.assertEqual(len(first["laps"]), 1)

    def test_sync_keeps_start_time_and_location(self):
        activities = []
        coros.normalize("querySportRecords", reply(RECORDS), {}, activities, ZoneInfo("UTC"))
        [(day, a, label)] = activities
        self.assertEqual((day, label, a["title"]), ("2026-04-12", "1234567890", "Riverside Loop"))
        self.assertEqual(a["time"], datetime.fromtimestamp(1776000000, UTC).strftime("%H:%M:%S"))


if __name__ == "__main__":
    unittest.main()
