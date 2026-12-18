import base64
import gzip
import io
import json
import os
import secrets
import tempfile
import time
import unittest
import zipfile
from contextlib import closing
from datetime import date, timedelta
from unittest.mock import patch

from openhealth import connectors, create_app, insights, portable, store
from openhealth.connectors import garmin, intervals
from test_activity import fit_file


class RunNow:
    def __init__(self, *, target, **kwargs):
        self.target = target

    def start(self):
        self.target()


def fake_jwt(exp):
    header = base64.urlsafe_b64encode(b'{"alg":"HS256","typ":"JWT"}').rstrip(b"=").decode()
    payload = base64.urlsafe_b64encode(json.dumps({"exp": int(exp)}).encode()).rstrip(b"=").decode()
    return f"{header}.{payload}.signature"


class GarminConnectorTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"OPENHEALTH_BIND": "127.0.0.1", "OPENHEALTH_OFFLINE": "0"})
        env.start()
        self.addCleanup(env.stop)
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.app = create_app(self.dir.name, "http://localhost")
        self.app.testing = True
        self.c = self.app.test_client()
        self.headers = {"X-OpenHealth": "1"}
        self.c.post("/api/setup", json={"name": "Test", "password": secrets.token_urlsafe(16)}, headers=self.headers)
        self.day = (date.today() - timedelta(days=1)).isoformat()
        self.prev = (date.today() - timedelta(days=2)).isoformat()
        self.api_key = "garmin-personal-secret-key"
        self.jwt = fake_jwt(time.time() + 3600)
        self.calls = []
        self.fail_once_401 = False

    def issuer(self, method, path, *, headers=None, params=None, binary=False):
        self.calls.append((method, path, headers, params, binary))
        if path == garmin.TOKEN_PATH:
            self.assertEqual(headers["Authorization"], f"ApiKey {self.api_key}")
            return self.jwt
        if self.fail_once_401:
            self.fail_once_401 = False
            raise garmin.Problem("Garmin returned HTTP 401.", 502)
        self.assertEqual(headers["Authorization"], f"Bearer {self.jwt}")
        if path == "/userprofile-service/userprofile/settings":
            return {"timeZone": "UTC"}
        if path == "/usersummary-service/v2/dailysummaries":
            return {"data": [
                {"calendarDate": self.day, "totalSteps": 11200, "restingHeartRate": 49, "activeKilocalories": 720,
                 "totalDistanceMeters": 9500, "moderateIntensityMinutes": 30, "vigorousIntensityMinutes": 15,
                 "averageStressLevel": 24, "averageSpo2": 97, "avgWakingRespirationValue": 14.5},
                {"calendarDate": self.prev, "totalSteps": 0, "activeKilocalories": 0},
            ]}
        if path == "/sleep-service/sleep/dailySleepSummariesByDate":
            return [{"calendarDate": self.day, "sleepTimeSeconds": 28800, "deepSleepSeconds": 5400,
                     "lightSleepSeconds": 16200, "remSleepSeconds": 7200, "awakeSleepSeconds": 600,
                     "sleepScores": {"overall": {"value": 89}}, "lowestHeartRate": 44}]
        if path.startswith("/hrv-service/hrv/daily/"):
            return {"hrvSummaries": [{"calendarDate": self.day, "lastNightAvg": 68}]}
        if path.startswith("/weight-service/weight/range/"):
            return {"dailyWeightSummaries": [{"summaryDate": self.day, "weight": 72400}]}  # grams -> 72.4 kg
        if path == "/activitylist-service/activities/search/activities":
            return [{
                "activityId": 987654321,
                "activityName": "Morning Tempo",
                "activityType": {"typeKey": "running"},
                "startTimeLocal": f"{self.day} 07:15:00",
                "movingDuration": 2400,
                "elapsedDuration": 2460,
                "distance": 8500,
                "averageHR": 156,
                "maxHR": 174,
                "elevationGain": 95,
                "calories": 580,
                "averageRunningCadenceInStepsPerMinute": 176,
                "avgPower": 290,
                "normPower": 298,
                "activityTrainingLoad": 112,
                "vO2MaxValue": 57,
                "fastestSplit_5000": 1295,
                "avgVerticalOscillation": 8.4,
                "avgStrideLength": 128,
            }]
        if path == "/activity-service/activity/987654321":
            return {"locationName": "Green Lake", "summaryDTO": {"averageSpeed": 3.54, "activityTrainingLoad": 112, "trainingEffect": 3.4}}
        if path == "/download-service/files/activity/987654321":
            self.assertTrue(binary)
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                z.writestr("987654321_ACTIVITY.fit", fit_file())
            return buf.getvalue()
        return []

    def test_connect_poll_detail_fit_and_disconnect(self):
        with patch("openhealth.connectors.garmin.request", side_effect=self.issuer), patch("openhealth.threading.Thread", RunNow):
            resp = self.c.post("/api/connectors/garmin/connect", headers=self.headers, json={"api_key": self.api_key})
            self.assertEqual(resp.status_code, 200)
            state = self.c.get("/api/state").json
            self.assertTrue(state["connected"])
            g_state = next(c for c in state["connectors"] if c["id"] == "garmin")
            self.assertTrue(g_state["connected"])
            self.assertEqual(g_state["poll"]["status"], "success")
            [d] = state["days"]
            self.assertEqual((d["steps"], d["rhr"], d["hrv"], d["sleep"], d["sleep_score"], d["sleep_hr_min"]),
                             (11200, 49, 68, 480, 89, 44))
            self.assertEqual((d["weight"], d["vo2"], d["stress"], d["exercise"]), (72.4, 57, 24, 45))
            self.assertEqual(d["workout_km"], 8.5)

            # Secret key is Fernet-encrypted at rest and never appears in raw archive files.
            with closing(store.connect(self.dir.name)) as db:
                self.assertNotIn(self.api_key, store.get(db, "conn:garmin:auth"))
            file_sha = self.c.get("/api/files").json[0]["sha"]
            self.assertNotIn(self.api_key.encode(), self.c.get("/api/files/" + file_sha).data)

            # Activity detail & on-demand FIT ZIP download link to the Garmin summary without creating a duplicate session.
            act = next(i for i in state["items"] if i["kind"] == "activity")
            detail = self.c.get(f"/api/activities/{act['id']}/detail").json
            self.assertTrue(detail["available"])
            self.assertEqual((detail["provider"], detail["location"], detail["can_fit"]), ("Garmin", "Green Lake", True))

            fit_resp = self.c.post(f"/api/activities/{act['id']}/fit", headers=self.headers, json={})
            self.assertEqual(fit_resp.status_code, 200)
            after = self.c.get("/api/state").json
            self.assertEqual(after["duplicates"], 1)
            acts = [i for i in after["items"] if i["kind"] == "activity"]
            self.assertEqual(len(acts), 1)
            self.assertEqual(acts[0]["source"], "FIT")
            self.assertTrue(acts[0]["has_trace"])

            # 401 refreshes the JWT transparently once.
            self.fail_once_401 = True
            self.assertEqual(self.c.post("/api/connectors/garmin/sync", headers=self.headers, json={"days": 3}).status_code, 202)
            self.assertEqual(next(c for c in self.c.get("/api/state").json["connectors"] if c["id"] == "garmin")["poll"]["status"], "success")

            # Disconnect removes credentials but preserves imported records.
            self.assertTrue(self.c.post("/api/connectors/garmin/disconnect", headers=self.headers, json={}).json["revoked"])
            self.assertFalse(self.c.get("/api/state").json["connected"])
            self.assertEqual(len(self.c.get("/api/state").json["days"]), 1)

    def test_garmin_history_backfill_and_rate_limit(self):
        with closing(store.connect(self.dir.name)) as db:
            g = connectors.get("garmin")
            with db:
                g.start_history(db, "2026-06-01")
            polled = []

            def fake_poll(db_, key_, start, end):
                polled.append((start, end))
                with store.tracked(db_, "Garmin") as run:
                    if start >= "2026-03-01":
                        run.counts["added"] = 1
                return run.id

            with patch.object(g, "poll", side_effect=fake_poll):
                while g.history_step(db, None):
                    pass
            self.assertEqual(len(polled), 5)
            self.assertTrue(g.history_state(db)["done"])

            # Rate-limit pause does not advance the cursor or skip the month.
            with db:
                g.start_history(db, "2026-06-01")

            def limited_poll(db_, key_, start, end):
                with store.tracked(db_, "Garmin") as run:
                    run.warn("dailysummaries: Garmin returned HTTP 429.")
                return run.id

            with patch.object(g, "poll", side_effect=limited_poll):
                g.history_step(db, None)
                self.assertIsNone(g.history_step(db, None))
            state = g.history_state(db)
            self.assertEqual((state["end"], state["done"]), ("2026-05-31", False))
            self.assertTrue(state["wait"])


class IntervalsConnectorTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"OPENHEALTH_BIND": "127.0.0.1", "OPENHEALTH_OFFLINE": "0"})
        env.start()
        self.addCleanup(env.stop)
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.app = create_app(self.dir.name, "http://localhost")
        self.app.testing = True
        self.c = self.app.test_client()
        self.headers = {"X-OpenHealth": "1"}
        self.c.post("/api/setup", json={"name": "Test", "password": secrets.token_urlsafe(16)}, headers=self.headers)
        self.day = (date.today() - timedelta(days=1)).isoformat()
        self.api_key = "intervals-secret-token"

    def issuer(self, method, path, *, auth=None, params=None, binary=False):
        self.assertEqual(auth, ("API_KEY", self.api_key))
        if path == "/athlete/0":
            return {"id": "i99123", "name": "Alex"}
        if path == "/athlete/i99123/wellness":
            return [{"id": self.day, "weight": 68.5, "restingHR": 51, "hrv": 64, "sleepSecs": 27000,
                     "sleepScore": 85, "steps": 8450, "spO2": 98, "respiration": 14, "vo2max": 56, "readiness": 82}]
        if path == "/athlete/i99123/activities":
            return [{
                "id": "iAct42",
                "start_date_local": f"{self.day}T06:30:00",
                "type": "Run",
                "name": "Wahoo Easy Run",
                "moving_time": 1800,
                "elapsed_time": 1850,
                "distance": 6200,
                "average_heartrate": 142,
                "max_heartrate": 158,
                "total_elevation_gain": 45,
                "average_cadence": 88,  # per-leg -> doubled to 176
                "icu_average_watts": 265,
                "calories": 410,
                "icu_training_load": 58,
                "perceived_exertion": 5,
            }]
        if path == "/activity/iAct42/file":
            self.assertTrue(binary)
            return gzip.compress(fit_file())
        return []

    def test_connect_poll_fit_gz_and_restore_guard(self):
        with patch("openhealth.connectors.intervals.request", side_effect=self.issuer), patch("openhealth.threading.Thread", RunNow):
            resp = self.c.post("/api/connectors/intervals/connect", headers=self.headers, json={"api_key": self.api_key})
            self.assertEqual(resp.status_code, 200)
            state = self.c.get("/api/state").json
            ic = next(c for c in state["connectors"] if c["id"] == "intervals")
            self.assertTrue(ic["connected"])
            self.assertEqual(ic["config"]["athlete_id"], "i99123")
            [d] = state["days"]
            self.assertEqual((d["weight"], d["rhr"], d["hrv"], d["sleep"], d["steps"], d["vo2"], d["recovery"]),
                             (68.5, 51, 64, 450, 8450, 56, 82))
            act = next(i for i in state["items"] if i["kind"] == "activity")
            self.assertEqual((act["title"], act["cadence"], act["power"], act["effort"]), ("Wahoo Easy Run", 176, 265, 5))

            # Download gzipped FIT original and link cleanly.
            self.assertEqual(self.c.post(f"/api/activities/{act['id']}/fit", headers=self.headers, json={}).status_code, 200)
            after = self.c.get("/api/state").json
            self.assertEqual(after["duplicates"], 1)

            # Sync-all endpoint works across connected devices.
            self.assertEqual(self.c.post("/api/connectors/sync", headers=self.headers, json={"days": 3}).status_code, 202)

        # Backup restore refuses a vault with any connected device.
        with closing(store.connect(self.dir.name)) as db:
            self.assertTrue(connectors.any_connected(db))
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                z.writestr("openhealth.json", "{}")
            with self.assertRaises(portable.Problem):
                portable.restore(db, buf)


class SourcePriorityTest(unittest.TestCase):
    def test_per_category_preferences_and_global_priority(self):
        rows = [
            {"id": "1", "kind": "daily", "day": "2026-06-01", "source": "COROS", "updated": "2026-06-01T10:00:00",
             "sleep": 470, "hrv": 65, "steps": 9000, "weight": 71.0},
            {"id": "2", "kind": "daily", "day": "2026-06-01", "source": "Garmin", "updated": "2026-06-01T09:00:00",
             "sleep": 440, "hrv": 58, "steps": 10500, "weight": 70.5},
            {"id": "3", "kind": "daily", "day": "2026-06-01", "source": "Intervals.icu", "updated": "2026-06-01T11:00:00",
             "weight": 70.2, "steps": 8000},
            {"id": "4", "kind": "daily", "day": "2026-06-01", "source": "Manual", "updated": "2026-06-01T08:00:00",
             "weight": 70.0},
        ]
        profile = {
            "sleep_goal": 480,
            "source_priority": ["Garmin", "COROS", "Intervals.icu"],
            "source_preferences": {"sleep": "COROS", "hrv_rhr": "COROS", "steps": "Garmin", "body": "Intervals.icu"},
        }
        [day], _, _ = insights.summarize(rows, profile)
        self.assertEqual((day["sleep"], day["sources"]["sleep"]), (470, "COROS"))
        self.assertEqual((day["hrv"], day["sources"]["hrv"]), (65, "COROS"))
        self.assertEqual((day["steps"], day["sources"]["steps"]), (10500, "Garmin"))
        # Manual always wins over preferred device.
        self.assertEqual((day["weight"], day["sources"]["weight"]), (70.0, "Manual"))

    def test_profile_validates_source_preferences(self):
        with tempfile.TemporaryDirectory() as folder:
            app = create_app(folder, "http://localhost")
            c = app.test_client()
            h = {"X-OpenHealth": "1"}
            c.post("/api/setup", json={"name": "Test", "password": secrets.token_urlsafe(16)}, headers=h)
            ok = c.post("/api/profile", json={
                "source_priority": ["Garmin", "COROS"],
                "source_preferences": {"sleep": "COROS", "steps": "Garmin"},
            }, headers=h)
            self.assertEqual(ok.status_code, 200)
            self.assertEqual(ok.json["source_preferences"], {"sleep": "COROS", "steps": "Garmin"})
            bad = c.post("/api/profile", json={"source_preferences": {"unknown": "Garmin"}}, headers=h)
            self.assertEqual(bad.status_code, 400)


if __name__ == "__main__":
    unittest.main()
