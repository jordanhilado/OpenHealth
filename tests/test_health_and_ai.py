import io
import json
import os
import secrets
import unittest
from collections import defaultdict
from contextlib import closing
from datetime import date
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from zipfile import ZipFile
from zoneinfo import ZoneInfo

from openhealth import coros, create_app, model, providers, running, store


class MeasurementTests(unittest.TestCase):
    def test_best_windows_keep_elapsed_time_and_never_cross_missing_streams(self):
        times = [i * 10 for i in range(181)]
        points = running.streams({"time": times, "distance": [t * 3 for t in times]})
        best = running.analyze(points, "road")["best_efforts"]
        self.assertAlmostEqual(best["5000"], 5000 / 3, places=3)
        self.assertNotIn("5000", running.analyze(points[:88] + points[92:], "road")["best_efforts"])
        paused = running.streams({"time": times, "distance": [t * 3 for t in times],
                                  "moving": [not 850 <= t < 900 for t in times]})
        self.assertAlmostEqual(running.analyze(paused, "road")["best_efforts"]["5000"], 5000 / 3 + 50, places=3)

    def test_coros_uses_only_sleep_stage_pulse_not_day_minimum(self):
        def reply(name, args):
            if name == "querySleepStages":
                return {"structuredContent": {"stages": [
                    {"start": "2026-02-01T23:30:00Z", "end": "2026-02-02T04:45:00Z", "stage": "deep"},
                    {"start": "2026-02-02T04:20:00Z", "end": "2026-02-02T04:30:00Z", "stage": "awake"}]}}
            if args["startDate"] == "20260201":
                return {"structuredContent": [{"timestamp": "2026-02-01T23:55:00Z", "hr": 53}]}
            bins = ["-"] * 60
            bins[5], bins[28], bins[45] = "56/48+12", "35", "37"
            return {"content": [{"type": "text", "text": "04:00 | " + " ".join(bins)}]}
        client = Mock()
        client.call.side_effect = reply
        days = defaultdict(dict)
        d = date(2026, 2, 2)
        coros.fetch_sleep(client, d, d, ZoneInfo("UTC"), days, [], Mock())
        self.assertEqual(days, {"2026-02-02": {"sleep_hr_min": 48}})
        coros.normalize("queryDailyHealthData", {"structuredContent": {"date": d.isoformat(), "minHR": 30}}, days, [])
        self.assertEqual(days[d.isoformat()]["sleep_hr_min"], 48)

    def test_step_bins_must_reconcile_with_daily_total(self):
        bins = [None] * 23 + [125]
        self.assertEqual(model.clean("daily", {"step_hours": bins})["steps"], 125)
        with self.assertRaises(model.Problem):
            model.clean("daily", {"steps": 300, "step_hours": bins})


class VaultIntegrationTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, {"OPENHEALTH_BIND": "127.0.0.1", "OPENHEALTH_AI_PROVIDER": "off",
                                     "OPENHEALTH_OFFLINE": "0", "OPENHEALTH_OLLAMA": ""})
        env.start()
        self.addCleanup(env.stop)
        self.root = tmp.name
        self.app = create_app(tmp.name, "http://localhost")
        self.app.testing = True
        self.c = self.app.test_client()
        self.headers = {"X-OpenHealth": "1"}
        self.pwd = secrets.token_urlsafe(18)
        self.secret = secrets.token_urlsafe(28)
        self.post("setup", {"name": "Test", "password": self.pwd, "timezone": "America/Los_Angeles"})

    def post(self, path, data):
        return self.c.post("/api/" + path, headers=self.headers, json=data)

    def connect(self, name="anthropic"):
        return self.post("inference", {"provider": name, "password": self.pwd, "api_key": self.secret})

    def test_apple_pulse_is_attributed_to_wake_day_and_hours_follow_chosen_step_source(self):
        xml = b"""<HealthData>
        <Record type="HKQuantityTypeIdentifierHeartRate" value="47" startDate="2026-04-10 23:45:00 -0700"/>
        <Record type="HKQuantityTypeIdentifierHeartRate" value="51" startDate="2026-04-11 02:15:00 -0700"/>
        <Record type="HKQuantityTypeIdentifierHeartRate" value="40" startDate="2026-04-11 03:00:00 -0700"/>
        <Record type="HKQuantityTypeIdentifierHeartRate" value="42" startDate="2026-04-11 13:22:00 -0700"/>
        <Record type="HKQuantityTypeIdentifierStepCount" sourceName="Phone" value="7100" startDate="2026-04-11 09:00:00 -0700"/>
        <Record type="HKQuantityTypeIdentifierStepCount" sourceName="COROS" value="1200" startDate="2026-04-11 12:00:00 -0700"/>
        <Record type="HKCategoryTypeIdentifierSleepAnalysis" value="HKCategoryValueSleepAnalysisAsleepCore"
          startDate="2026-04-10 22:30:00 -0700" endDate="2026-04-11 06:00:00 -0700"/>
        <Record type="HKCategoryTypeIdentifierSleepAnalysis" value="HKCategoryValueSleepAnalysisAwake"
          startDate="2026-04-11 02:45:00 -0700" endDate="2026-04-11 03:05:00 -0700"/>
        </HealthData>"""
        r = self.c.post("/api/import", data={"file": (io.BytesIO(xml), "export.xml")}, headers=self.headers)
        self.assertEqual(r.status_code, 200)
        before, after = self.c.get("/api/state").json["days"]
        self.assertNotIn("sleep_hr_min", before)
        self.assertEqual((after["sleep_hr_min"], after["steps"], after["step_hours"][12]), (47, 1200, 1200))
        self.assertIsNone(after["step_hours"][9])
        self.post("entries", {"kind": "daily", "day": after["day"], "steps": 4300})
        self.assertNotIn("step_hours", self.c.get("/api/state").json["days"][-1])

    def test_official_finish_corrections_are_not_extra_workouts(self):
        data = {"day": "2026-01-31", "kind": "race_result", "distance": 5, "seconds": 1210}
        self.assertEqual(self.post("entries", data).status_code, 200)
        self.assertEqual(self.post("entries", data | {"seconds": 1220}).json["outcome"], "changed")
        self.assertEqual(self.post("entries", data | {"distance": 12}).status_code, 400)
        state = self.c.get("/api/state").json
        self.assertEqual(state["days"], [])
        self.assertEqual([r["seconds"] for r in state["items"]], [1220])

    def test_credentials_are_write_only_and_remote_requests_need_specific_consent(self):
        self.assertEqual(self.post("inference", {"provider": "anthropic", "api_key": self.secret}).status_code, 403)
        r = self.connect()
        self.assertEqual(r.json["provider"], "anthropic")
        self.assertNotIn(self.secret.encode(), r.data)
        with closing(store.connect(self.root)) as db:
            self.assertNotIn(self.secret, store.get(db, "inference"))
        ask = {"mode": "anthropic", "question": "Show trends"}
        with patch("openhealth.services.request_json", return_value={"content": [{"type": "text", "text": "Test answer"}]}) as call:
            self.assertEqual(self.post("ask", ask).status_code, 403)
            with patch.dict(os.environ, {"OPENHEALTH_OFFLINE": "1"}):
                self.assertEqual(self.post("ask", ask | {"consent": True}).status_code, 403)
            self.assertEqual(self.post("ask", ask | {"mode": "openai", "consent": True}).status_code, 409)
            call.assert_not_called()
            self.assertEqual(self.post("ask", ask | {"consent": True}).json["answer"], "Test answer")
            self.assertEqual(call.call_args.args[2], "https://api.anthropic.com/v1/messages")
            self.assertEqual(call.call_args.kwargs["headers"]["x-api-key"], self.secret)
            self.assertNotIn(self.secret, json.dumps(call.call_args.kwargs["json"]))
        for path in ("state", "session", "entries", "export/json"):
            self.assertNotIn(self.secret.encode(), self.c.get("/api/" + path).data)
        response = self.c.get("/api/export/zip")
        with ZipFile(io.BytesIO(response.data)) as z:
            self.assertFalse(any(self.secret.encode() in z.read(n) for n in z.namelist()))
        response.close()
        self.assertFalse(self.connect("off").json["ai"])
        self.assertEqual(self.post("ask", ask | {"consent": True}).status_code, 409)

    def test_claude_structured_weekly_plan(self):
        self.connect()
        slot = {"title": "Easy hour", "note": "Keep it relaxed", "steps": [{"label": "Jog", "share": 3}, {"label": "Walk", "share": 1}]}
        reply = {"content": [{"type": "text", "text": json.dumps({"slots": [slot] * 2})}]}
        with patch("openhealth.services.request_json", return_value=reply) as call:
            args = {"start": "2026-05-17", "weeks": 2, "goal": "Run 5K", "level": "New", "days": [1, 4], "minutes": 40,
                    "model": "anthropic", "consent": True}
            preview = self.post("plan/training", args).json
            self.assertEqual((len(preview), preview[1]["title"]), (4, "Easy hour"))
            self.assertEqual([b["minutes"] for b in preview[0]["blocks"]], [.75 * preview[0]["duration"], .25 * preview[0]["duration"]])
            self.assertFalse(call.call_args.kwargs["json"]["output_config"]["format"]["schema"]["additionalProperties"])
            self.assertEqual(self.post("plan/training", args | {"save": True, "preview": preview}).json, preview)
            self.assertEqual(call.call_count, 1)

    def test_native_gemini_and_compatible_text_routes(self):
        for name in ("openai", "gemini", "mistral", "xai", "groq", "deepseek", "openrouter", "azure", "compatible"):
            with self.subTest(name=name), patch.dict(os.environ, {"OPENHEALTH_AZURE_URL": "https://example.org/openai/v1",
                                                                 "OPENHEALTH_COMPATIBLE_URL": "https://example.org/v1"}):
                cfg = providers.validated(name, "model", self.secret)
                data = ({"candidates": [{"content": {"parts": [{"text": "ok"}]}}]} if name == "gemini" else
                        {"choices": [{"message": {"content": "ok"}}]})
                call = Mock(return_value=data)
                self.assertEqual(providers.complete(call, cfg, "coach", "question"), "ok")
                self.assertNotIn(self.secret, call.call_args.args[2])
                self.assertIn(self.secret, str(call.call_args.kwargs["headers"]))
