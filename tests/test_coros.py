import base64
import hashlib
import json
import os
import secrets
import tempfile
import unittest
from collections import defaultdict
from contextlib import closing
from datetime import date, timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from openhealth import coros, create_app, overnight, store


class RunNow:
    def __init__(self, *, target, **kwargs):
        self.target = target

    def start(self):
        self.target()


class CorosTest(unittest.TestCase):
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
        self.date = date.today() - timedelta(days=1)
        self.responses = {
            "queryDailyHealthData": f"{self.date}\nSteps: 10,345 | Resting HR: 53 bpm\nStress: 25",
            "querySleepOverview": f"""Sleep Overview
{self.date}
Sleep Score: 91
Daily Sleep: 8h 12min (incl. naps)
Main Sleep (asleep): 7h 57min
Deep Sleep Ratio: 27%
Light Sleep Ratio: 41%
REM Ratio: 31%
Awake Time: 5 min
Main Sleep Window: {self.date} 00:28 - {self.date} 08:30
Naps Total: 15 min""",
            "querySportRecords": f"""Sport Records — 2026-01-01 to {self.date} (1 records)
1. Running — {self.date}
   Duration: 0:41:15 | Distance: 8.15 km
   Average Pace: 5:04 /km""",
            "querySleepHrv": {"days": [{"date": self.date.strftime("%Y%m%d"), "averageHRV": 71}]},
        }
        self.rpc_calls = []
        self.access = secrets.token_urlsafe(24)
        self.refresh = secrets.token_urlsafe(24)

    def issuer(self, base, path, **kw):
        self.assertEqual(base, "https://mcpeu.coros.com")
        if path == "/connect/register":
            self.assertEqual(kw["json"]["redirect_uris"], ["http://localhost/coros/callback"])
            return {"client_id": "test-client"}
        if path == "/oauth2/token":
            form = kw["data"]
            if form["grant_type"] == "authorization_code":
                challenge = hashlib.sha256(form["code_verifier"].encode()).digest()
                self.assertEqual(base64.urlsafe_b64encode(challenge).rstrip(b"=").decode(), self.params["code_challenge"][0])
                return {"access_token": self.access, "refresh_token": self.refresh, "expires_in": 1}
            self.assertEqual(form["refresh_token"], self.refresh)
            return {"access_token": self.access, "expires_in": 7200}
        self.assertEqual(path, "/mcp")
        self.assertEqual(kw["headers"]["Authorization"], "Bearer " + self.access)
        req = kw["json"]
        if req["method"] == "initialize":
            result = {"protocolVersion": "2025-06-18"}
        elif req["method"] == "tools/list":
            result = {"tools": [{"name": n} for n in [*self.responses, "saveWeight", "uploadActivityFile"]]}
        else:
            self.assertEqual(req["method"], "tools/call")
            self.rpc_calls.append(req["params"])
            content = self.responses[req["params"]["name"]]
            if isinstance(content, str):
                result = {"content": [{"type": "text", "text": content}]}
            else:
                result = {"structuredContent": content}
        return {"id": req["id"], "result": result}

    def test_code_flow_refresh_normalize_repeat_and_disconnect(self):
        with patch("openhealth.coros.post", side_effect=self.issuer), patch("openhealth.threading.Thread", RunNow):
            response = self.c.post("/api/coros/authorize", headers=self.headers, json={"region": "eu"})
            url = urlsplit(response.json["url"])
            self.params = parse_qs(url.query)
            self.assertEqual(self.params["code_challenge_method"], ["S256"])
            self.assertEqual(self.params["resource"], ["https://mcpeu.coros.com/mcp"])
            self.c.get("/coros/callback?code=test&state=wrong")
            self.assertFalse(self.c.get("/api/state").json["connected"])
            self.c.get("/coros/callback", query_string={"code": "test", "state": self.params["state"][0]})
            state = self.c.get("/api/state").json
            self.assertTrue(state["connected"])
            self.assertEqual(state["poll"]["status"], "success")
            [d] = state["days"]
            self.assertEqual((d["steps"], d["hrv"], d["sleep"], d["rhr"], d["training"]), (10345, 71, 477, 53, 41.2))
            self.assertEqual(d["sleep_score"], 91)
            self.assertEqual(d["workout_km"], 8.15)
            self.assertTrue(all(c["name"].startswith("query") for c in self.rpc_calls))
            self.c.post("/api/coros/sync", headers=self.headers, json={"days": 7})
            self.assertEqual(self.c.get("/api/state").json["poll"]["unchanged"], 2)
            with closing(store.connect(self.dir.name)) as db:
                self.assertNotIn(self.access, store.get(db, "coros"))
            first = self.c.get("/api/files").json[0]["sha"]
            raw = self.c.get("/api/files/" + first).data
            self.assertIn(b"Main Sleep Window", raw)
            self.assertNotIn(self.access.encode(), raw)
            self.assertNotIn(self.refresh.encode(), raw)
            self.responses["querySleepHrv"] = "Changed format"
            self.c.post("/api/coros/sync", headers=self.headers, json={"days": 7})
            self.assertEqual(self.c.get("/api/state").json["poll"]["status"], "partial")
        with patch("openhealth.coros.post", return_value={}) as revoke:
            self.assertTrue(self.c.post("/api/coros/disconnect", json={}, headers=self.headers).json["revoked"])
            self.assertEqual(revoke.call_count, 2)
        self.assertFalse(self.c.get("/api/state").json["connected"])
        self.assertEqual(len(self.c.get("/api/state").json["days"]), 1)

    def test_streamed_reply_and_error_status(self):
        with patch("openhealth.coros.requests.post") as send:
            response = send.return_value.__enter__.return_value
            response.status_code = 200
            response.headers = {"Content-Type": "text/event-stream; charset=utf-8"}
            response.iter_content.return_value = [b'event: message\r\ndata: {"id":', b'2,"result":{"ok":true}}\r\n\r\n']
            self.assertTrue(coros.post(coros.REGIONS["us"], "/mcp")["result"]["ok"])
            response.status_code = 429
            with self.assertRaisesRegex(coros.Problem, "Rate limit"):
                coros.post(coros.REGIONS["us"], "/mcp")

    def test_recent_only_tools_are_not_used_for_historical_dates(self):
        catalog = {"queryDailyHealthData": {"days": {}}, "querySleepData": {"startDate": {}, "endDate": {}}}
        calls = dict(coros.requests_for(catalog, self.date, self.date, self.date + timedelta(days=1)))
        self.assertNotIn("queryDailyHealthData", calls)
        self.assertEqual(calls["querySleepData"]["startDate"], self.date.strftime("%Y%m%d"))

    def test_automatic_poll_catches_up_after_downtime_and_respects_opt_out(self):
        with closing(store.connect(self.dir.name)) as db, db:
            store.put(db, "coros", "opaque")
            old = (self.date - timedelta(days=6)).isoformat() + "T00:00:00+00:00"
            db.execute("INSERT INTO runs(source,started,ended,status,added) VALUES('COROS',?,?,'success',1)", (old, old))
        with patch("openhealth.coros.poll") as poll, patch("openhealth.threading.Thread", RunNow):
            self.app.extensions["auto_sync"]()
            self.assertEqual(poll.call_args.args[2], old[:10])
            self.c.post("/api/profile", json={"sync_minutes": 0}, headers=self.headers)
            self.app.extensions["auto_sync"]()
            poll.assert_called_once()


def quoted(text):
    """COROS MCP replies arrive as JSON-encoded strings inside the text content."""
    return {"content": [{"type": "text", "text": json.dumps(text)}], "isError": False}


class CorosTextFormatTest(unittest.TestCase):
    """Synthetic values in the plain-text layout COROS's MCP tools returned in December 2026."""

    def parse(self, replies):
        days, activities = defaultdict(dict), []
        counts = [coros.normalize(name, quoted(text), days, activities, ZoneInfo("UTC")) for name, text in replies]
        return counts, days, activities

    def test_encoded_daily_sleep_hrv_evolab_and_sport_replies(self):
        counts, days, activities = self.parse([
            ("queryDailyHealthData", """Daily Health Data — 20261201 to 20261202 | Resting HR (current): 44 bpm | HRV Baseline: 40 ms
Note: sleep entries are dated by their wake-up day.

--- 20261202 ---
Steps: 9,120 | Calories: 640 kcal | Exercise: 41 min
Average Stress: 31
Relaxed: No data
Heart Rate: Avg 58 bpm | Min 39 bpm | Max 171 bpm
Test RHR: 52 bpm
Sleep Summary:
  Total: 8h 10min | Deep: 1h 30min | Light: 4h 0min | REM: 2h 30min | Awake: 10 min
  Sleep HR: Avg 46 bpm | Min 42 bpm | Max 70 bpm

--- 20261201 ---
Steps: 0 | Calories: 0 kcal | Exercise: 0 min"""),
            ("queryDailyHealthData", "Weight — 2026-12-01 to 2026-12-02 (kg)\n2026-12-02: 70.5"),
            ("queryDailyHealthData", "Weight — 2026-12-01 to 2026-12-02 (lbs)\n2026-12-01: 155.4"),
            ("querySleepOverview", """Sleep Overview
========================
2026-12-02
Sleep Score: 88
Daily Sleep: 8h 0min (incl. naps)
Main Sleep (asleep): 8h 0min
Deep Sleep Ratio: 20%
Light Sleep Ratio: 50%
REM Ratio: 30%
Awake Time: 10 min
Main Sleep Window: 2026-12-01 23:30 - 2026-12-02 07:40"""),
            ("querySleepHrv", """Sleep HRV — 2026-12-01 to 2026-12-02
========================
HRV Assessment — Last 2 days
2026-12-02:
  HRV Avg: 101 ms — Normal
  Normal Range: 90 - 120 ms
  Baseline: 105 ms

Sleep HRV Time Series — Last 2 days
2026-12-02:
  timestamp=1796170000, timezone=0, hrv=77 ms, status=4, confidence=90000"""),
            ("queryEvoLab", """EvoLab — 2026-12-01 to 2026-12-02
2026-12-02: VO2max 58, running level 80.2, threshold pace 4:10 /km, threshold HR 160 bpm, load 6-week 70, load 7-day 65, ratio 0.93
2026-12-01: load 6-week 69, load 7-day 60, ratio 0.87"""),
            ("queryEvoLab", "Recovery — 2026-12-01 to 2026-12-03\n2026-12-03: 0 %\n2026-12-02: 81 %"),
            ("querySportRecords", """Sport Records — 2026-12-01 to 2026-12-02 (1 records)
========================

1. Outdoor Run — 2026-12-02
   Location: Sample Park
   Duration: 40:30 | Distance: 9.10 km
   Average Pace: 4:27 /km | Avg HR: 158 bpm | Calories: 610 kcal
   LabelId: 123 | SportType: 100"""),
        ])
        self.assertEqual(counts, [1, 1, 0, 1, 1, 1, 2, 1], "every reply maps except the weight in lbs")
        day = days["2026-12-02"]
        self.assertEqual({k: day[k] for k in ("steps", "kcal", "exercise", "stress", "hr", "rhr", "sleep_hr_min")},
                         {"steps": 9120, "kcal": 640, "exercise": 41, "stress": 31, "hr": 58, "rhr": 52, "sleep_hr_min": 42})
        self.assertEqual((day["sleep"], day["sleep_score"], day["deep"], day["awake"]), (480, 88, 96, 10))
        self.assertEqual(day["hrv"], 101, "nightly average, not the last time-series sample")
        self.assertEqual((day["vo2"], day["recovery"], day["weight"]), (58, 81, 70.5))
        self.assertNotIn("2026-12-01", days, "all-zero padding and unconverted weight units are skipped")
        self.assertEqual(days["2026-12-03"], {"recovery": 0}, "a real zero reading is kept")
        self.assertNotIn("load", day, "COROS's rolling 7-day load is not a daily value")
        [(when, run, uid)] = activities
        self.assertEqual((when, run["sport"], run["duration"], run["distance"], run["avg_hr"], uid),
                         ("2026-12-02", "Outdoor Run", 40.5, 9.1, 158, "123"))

    def test_encoded_text_reaches_overnight_parser(self):
        self.assertIn("line two", list(overnight.coros_values(quoted("line one\nline two"))))


class CorosHistoryTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        store.initialize(self.dir.name)
        self.db = store.connect(self.dir.name)
        self.addCleanup(self.db.close)
        self.polled, self.limited = [], False

    def poll(self, db, key, start, end):
        self.polled.append((start, end))
        with store.tracked(db, "COROS") as run:
            if self.limited:
                run.warn("querySleepOverview: COROS returned HTTP 429")
            elif start >= "2026-03-01":
                run.counts["added"] = 1
        return run.id

    def test_walks_back_monthly_until_three_empty_months(self):
        with self.db:
            coros.start_history(self.db, "2026-06-01")
        with patch("openhealth.coros.poll", side_effect=self.poll):
            while coros.history_step(self.db, None):
                pass
        self.assertEqual(self.polled[:2], [("2026-05-01", "2026-05-31"), ("2026-03-31", "2026-04-30")])
        self.assertEqual(len(self.polled), 5, "two months with data, then three empty months")
        self.assertTrue(store.get(self.db, "coros_history")["done"])

    def test_rate_limit_pauses_without_skipping_a_month(self):
        with self.db:
            coros.start_history(self.db, "2026-06-01")
        self.limited = True
        with patch("openhealth.coros.poll", side_effect=self.poll):
            coros.history_step(self.db, None)
            self.assertIsNone(coros.history_step(self.db, None), "waits before retrying")
        state = store.get(self.db, "coros_history")
        self.assertEqual((state["end"], state["done"]), ("2026-05-31", False))
        self.assertTrue(state["wait"])
