import gzip
import io
import json
import secrets
import unittest
from contextlib import closing
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from openhealth import coros, create_app, running, store


def stream(seconds, step=5, grade=0):
    return [[t, 140, t * 3 * grade, None, None, t * 3, 3, 200, True, None]
            for t in range(0, seconds + 1, step)]


class StreamTest(unittest.TestCase):
    def test_warmup_walking_pauses_and_minimum_steady_duration(self):
        points = stream(900)
        for p in points:
            if p[0] <= 300:
                p[1] = 80
            elif p[0] <= 360:
                p[8] = False
            elif p[0] <= 420:
                p[6] = 1.25
        a = running.analyze(points, "road")
        self.assertEqual((a["steady_min"], a["steady_hr"], a["raw_mps"]), (8, 140, 3))
        self.assertNotIn("gap_mps", running.analyze(points[:-1], "road"))

    def test_grade_matching_treadmills_drift_and_intervals(self):
        points = stream(3600, grade=.04)
        for p in points:
            if p[0] > 1950:
                p[1] = 150
        road = running.analyze(points, "road")
        self.assertGreater(road["gap_mps"], road["raw_mps"])
        self.assertAlmostEqual(road["drift_pct"], 100 * (1 - 140 / 150))
        self.assertNotIn("drift_pct", running.analyze(points[:-1], "road"))
        self.assertAlmostEqual(running.analyze(points, "road", 12600)["gap_mps"], 3.5)
        self.assertEqual(running.analyze(points, "treadmill", 12600)["gap_mps"], 3)
        for p in points:
            p[6] = 5 if p[0] % 10 else 2.3
        self.assertFalse(running.analyze(points, "treadmill")["steady"])

    def test_peak_power_uses_an_uninterrupted_twenty_minutes(self):
        points = stream(1500)
        for point in points:
            if point[0] > 300:
                point[7] = 280
        self.assertEqual(running.power_summary(points)["power20"], 280)
        points[125][7] = None
        self.assertNotIn("power20", running.power_summary(points))
        self.assertAlmostEqual(running.power_summary(stream(1200, 10))["weighted_power"], 200)


class HistoryTest(unittest.TestCase):
    def setUp(self):
        self.root = TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        app = create_app(self.root.name, "http://localhost")
        app.testing = True
        self.c = app.test_client()
        self.headers = {"X-OpenHealth": "1"}
        self.c.post("/api/setup", headers=self.headers, json={"name": "Test", "password": secrets.token_urlsafe(20)})

    def upload(self, filename, content, units="metric"):
        return self.c.post("/api/import", headers=self.headers,
                           data={"file": (io.BytesIO(content), filename), "csv_units": units})

    def test_steady_processing_precedes_preview_decimation(self):
        samples = {"time": list(range(3901)), "distance": [t * 3 for t in range(3901)],
                   "heartrate": [133] * 2101 + [140] * 1800, "watts": [275] * 3901}
        data = {"activity": {"id": 12345, "start_date": "2026-03-21T05:30:00Z", "sport_type": "TrailRun",
                             "name": "Hill race", "workout_type": 1, "moving_time": 3900},
                "streams": {k: {"data": v} for k, v in samples.items()}}
        payload = json.dumps(data).encode()
        self.assertEqual(self.upload("run.json", payload).json["added"], 1)
        self.assertEqual(self.upload("again.json", payload).json["unchanged"], 1)
        [a] = self.c.get("/api/state").json["items"]
        self.assertEqual((a["power20"], a["run_type"], a["race"], a["steady_min"]), (275, "trail", True, 60))
        self.assertAlmostEqual(a["drift_pct"], 5)
        self.assertAlmostEqual(a["distance"], 11.7)
        self.assertAlmostEqual(a["steady_hr"], 136.5)
        self.assertLessEqual(len(self.c.get("/api/entries/" + a["id"]).json["trace"]), 1000)
        samples["time"].pop()
        r = self.upload("missing.json", json.dumps(data).encode())
        self.assertEqual(r.status_code, 400)
        self.assertIn("align", r.json["error"])

    def test_archive_original_replaces_csv_summary_and_conserves_units(self):
        track = """<TrainingCenterDatabase><Activities><Activity Sport="Running"><Id>2026-04-14T08:00:00Z</Id>
          <Lap><TotalTimeSeconds>1200</TotalTimeSeconds><DistanceMeters>3800</DistanceMeters></Lap>
          </Activity></Activities></TrainingCenterDatabase>"""
        index = """Activity ID,Activity Date,Activity Name,Activity Type,Distance,Moving Time,Filename
123,2026-04-14,Long trail,Run,2.3,1200,activities/123.tcx.gz
456,2026-04-16,Easy,Run,4.0,2400,
"""
        buf = io.BytesIO()
        with ZipFile(buf, "w") as z:
            z.writestr("activities.csv", index)
            z.writestr("activities/123.tcx.gz", gzip.compress(track.encode()))
            z.writestr("other.csv", "ignored")
        r = self.upload("history.zip", buf.getvalue(), "us")
        self.assertEqual(r.json["added"], 2)
        [summary, file] = self.c.get("/api/state").json["items"]
        self.assertEqual((file["title"], file["distance"], file["run_type"]), ("Long trail", 3.8, "trail"))
        self.assertAlmostEqual(summary["distance"], 6.437376)
        self.assertNotIn("steady_hr", summary)
        tp = b"WorkoutDay,WorkoutType,TimeTotalInHours,DistanceInMeters,HeartRateAverage\n2026-04-17,Run,0.5,5000,140\n"
        garmin = b"Activity Type,Date,Title,Time,Distance,Avg HR\nRunning,2026-04-18 09:12:00,Easy,00:40:00,8.5,150\n"
        self.assertEqual(self.upload("workouts.csv", tp).json["added"], 1)
        self.assertEqual(self.upload("garmin.csv", garmin).json["added"], 1)
        rows = self.c.get("/api/state").json["items"][:2]
        self.assertEqual([(r["duration"], r["distance"]) for r in rows], [(40, 8.5), (30, 5)])

    def test_import_preserves_preprocessed_flags_weekly_mileage_and_drift(self):
        report = {"H0": 86, "RUNS": [["2025-04-12", 1, 12.5, 3.3, 3, 142, 1, 0, 1, "Trail"]],
                  "DRIFT": [["2025-04-12", 95, -1.5, 12.5, 1, 1]], "WEEKS": [["2025-04-07", 28.1]]}
        raw = json.dumps(report).encode()
        self.assertEqual(self.upload("report.json", raw).json["added"], 2)
        self.assertEqual(self.upload("same.json", raw).json["unchanged"], 2)
        [a, week] = self.c.get("/api/state").json["items"]
        self.assertEqual((a["steady"], a["outlier"], a["race"], a["drift_pct"], week["miles"]), (True, False, True, -1.5, 28.1))

    def test_automatic_fit_requests_are_bounded_and_skip_existing_streams(self):
        with closing(store.connect(self.root.name)) as db:
            with db:
                for i in range(1, 9):
                    day = f"2026-03-0{i}"
                    row = {"duration": 32, "distance": 5, "sport": "Running"}
                    store.save(db, "activity", day, "COROS", row)
                    if i == 8:
                        store.save(db, "activity", day, "FIT", row)
                with store.tracked(db, "COROS FIT 2026-03-07"):
                    pass
            with patch("openhealth.coros.extra") as fetch:
                coros.fetch_missing_files(db, None, "2026-03-01", "2026-03-08")
            self.assertEqual([x.args[3]["startDate"] for x in fetch.call_args_list], ["20260306", "20260305", "20260304"])

    def test_chart_event_and_settings_survive_reload(self):
        for data in ({"kind": "custom_chart", "title": "Recovery", "series": ["tsb", "hrv"]},
                     {"kind": "event", "title": "Local 5K", "category": "Race"}):
            r = self.c.post("/api/entries", json=data | {"day": "2026-05-19"}, headers=self.headers)
            self.assertEqual(r.status_code, 200)
        r = self.c.post("/api/profile", json={"runner": {"model": "pace", "target": 155, "ctl": 40}}, headers=self.headers)
        self.assertEqual(r.status_code, 200)
        r = self.c.post("/api/profile", json={"runner": {"ctl": 3, "atl": 6}}, headers=self.headers)
        self.assertEqual(r.status_code, 400)
        db = self.c.get("/api/state").json
        self.assertEqual(db["profile"]["runner"]["ctl"], 40)
        self.assertEqual({r["kind"] for r in db["items"]}, {"event", "custom_chart"})
