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

from openhealth import coach, connectors, coros, create_app, model, providers, running, store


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

    def test_overview_uses_the_saved_system_prompt_and_only_the_selected_days_context(self):
        self.connect()
        self.post("profile", {"birth_date": "1990-06-01", "focus": "Build endurance"})
        self.post("ask", {"question": "Remember that I prefer private mornings."})
        for day, steps in (("2026-02-01", 850), ("2026-04-01", 4000), ("2026-04-07", 6000),
                           ("2026-04-08", 1800), ("2026-04-09", 9900)):
            self.post("entries", {"kind": "daily", "day": day, "steps": steps})
        self.post("entries", {"kind": "journal", "day": "2026-04-08", "note": "Dear diary"})
        self.post("entries", {"kind": "activity", "day": "2026-04-08", "sport": "Running", "duration": 25,
                              "title": "Home address", "note": "Private route", "trace": [[0, 100, 10, 35, 38]]})
        self.post("entries", {"kind": "record", "day": "2026-04-08", "title": "Private record"})
        before = self.c.get("/api/state").json
        overview = before["overview"]
        args = {"provider": "anthropic", "day": "2026-04-08", "revision": overview["revision"]}
        result = {"content": [{"type": "text", "text": "A daily overview."}]}
        with patch("openhealth.services.request_json", return_value=result) as call:
            self.assertEqual(self.post("coach/overview", args).status_code, 403)
            args["consent"] = True
            self.assertEqual(self.post("coach/overview", args | {"day": "2026-04-05"}).status_code, 422)
            call.assert_not_called()
            self.assertEqual(self.post("coach/overview", args).json["text"], "A daily overview.")
            body = call.call_args.kwargs["json"]
            self.assertEqual(body["system"], overview["default_prompt"])
            [message] = body["messages"]
            raw = message["content"][0]["text"]
            prompt = json.loads(raw)
            self.assertEqual(prompt["readings"]["steps"], 1800)
            self.assertEqual(prompt["previous_7_days"]["steps"], {"mean": 5000, "days": 2})
            self.assertEqual(prompt["workouts"], [{"kind": "activity", "sport": "Running", "duration": 25}])
            for private in ("Test", "1990-06-01", "private mornings", "Dear diary", "Home address", "Private",
                            self.secret, "trace"):
                self.assertNotIn(private, raw)
            custom = "Write two lines about steps only.\nUse a relaxed tone."
            self.post("profile", {"overview_prompt": custom})
            self.post("profile", {"theme": "dark"})
            updated = self.c.get("/api/state").json
            self.assertFalse(updated["overview"]["summaries"])
            self.assertEqual(updated["coach"]["conversations"], before["coach"]["conversations"])
            self.assertEqual(updated["coach"]["memory"]["notes"], before["coach"]["memory"]["notes"])
            self.assertEqual(self.post("coach/overview", args).status_code, 409)
            args["revision"] = updated["overview"]["revision"]
            self.assertEqual(self.post("coach/overview", args).status_code, 200)
            self.assertEqual(call.call_args.kwargs["json"]["system"], custom)
            self.assertEqual(call.call_count, 2)
        self.assertEqual(self.post("profile", {"overview_prompt": "x" * 8001}).status_code, 400)
        self.assertEqual(self.c.get("/api/sample").json["profile"]["overview_prompt"], "")

    def test_coach_and_overview_follow_device_source_preferences(self):
        self.connect()
        day = "2026-04-08"
        with closing(store.connect(self.root)) as db, db:
            store.save(db, "daily", day, "Garmin", {"steps": 3100})
            store.save(db, "daily", day, "Intervals.icu", {"steps": 6500})
        with patch.object(connectors.get("garmin"), "connected", return_value=True):
            state = self.c.get("/api/state").json
            doc = self.c.get("/api/coach/memory.md").text
            self.assertEqual(doc, state["coach"]["memory"]["markdown"])
            self.assertIn("Garmin: connected", doc)
            self.assertIn("COROS: not connected", doc)
            self.assertNotIn("Garmin: connected", self.c.get("/api/sample").json["coach"]["memory"]["markdown"])
        args = {"provider": "anthropic", "consent": True, "day": day, "revision": state["overview"]["revision"]}
        with patch("openhealth.services.generate", return_value="Daily summary") as generate:
            self.assertEqual(self.post("coach/overview", args).status_code, 200)
            self.assertEqual(json.loads(generate.call_args.args[2])["readings"]["steps"], 3100)
            self.post("profile", {"source_preferences": {"steps": "Intervals.icu"}})
            updated = self.c.get("/api/state").json
            self.assertFalse(updated["overview"]["summaries"])
            args["revision"] = updated["overview"]["revision"]
            self.assertEqual(self.post("coach/overview", args).status_code, 200)
            self.assertEqual(json.loads(generate.call_args.args[2])["readings"]["steps"], 6500)
        answer = self.post("ask", {"question": "Steps?", "refs": ["day:" + day]}).json["answer"]
        self.assertIn("6500 steps (Intervals.icu)", answer)

    def test_automatic_overview_is_opt_in_today_only_and_not_repeated_on_reload(self):
        self.connect()
        state = self.c.get("/api/state").json
        day, overview = state["today"], state["overview"]
        self.post("entries", {"day": day, "kind": "daily", "sleep": 453})
        args = {"day": day, "provider": "anthropic", "revision": overview["revision"], "automatic": True}
        settings = {"overview_auto": True, "overview_target": overview["target"]}
        with patch("openhealth.services.generate", return_value="A good night.") as generate:
            self.assertEqual(self.post("coach/overview", args).status_code, 403)
            self.assertEqual(self.post("profile", settings).status_code, 403)
            self.assertEqual(self.post("profile", settings | {"consent": True}).status_code, 200)
            self.assertEqual(self.post("coach/overview", args | {"day": "2022-12-31"}).status_code, 403)
            with patch.dict(os.environ, {"OPENHEALTH_OFFLINE": "1"}):
                self.assertEqual(self.post("coach/overview", args).status_code, 403)
            generate.assert_not_called()
            summary = self.post("coach/overview", args).json
            self.assertEqual(self.c.get("/api/state").json["overview"]["summaries"][day], summary)
            self.assertEqual(self.post("coach/overview", args).json, summary)
            self.assertEqual(self.post("coach/overview", args | {"automatic": False}).status_code, 403)
            generate.assert_called_once()
        self.connect("openai")
        changed = self.c.get("/api/state").json["overview"]
        self.assertFalse(changed["automatic"])
        self.assertFalse(changed["summaries"])
        self.assertEqual(self.post("profile", settings | {"consent": True}).status_code, 403)

    def test_failed_automatic_overview_requires_a_manual_retry(self):
        self.connect()
        state = self.c.get("/api/state").json
        day, overview = state["today"], state["overview"]
        self.post("entries", {"day": day, "kind": "daily", "steps": 120})
        self.post("profile", {"overview_auto": True, "overview_target": overview["target"], "consent": True})
        args = {"day": day, "provider": "anthropic", "revision": overview["revision"], "automatic": True}
        with patch("openhealth.services.generate", side_effect=model.Problem("Provider unavailable.", 502)) as generate:
            self.assertEqual(self.post("coach/overview", args).status_code, 502)
            self.assertEqual(self.post("coach/overview", args).status_code, 409)
            generate.assert_called_once()
        with patch("openhealth.services.generate", return_value="Retry worked."):
            retry = self.post("coach/overview", args | {"automatic": False, "consent": True})
            self.assertEqual(retry.json["text"], "Retry worked.")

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

    def test_coach_limits_context_to_selected_data_and_same_conversation(self):
        self.connect()
        activity = self.post("entries", {"day": "2025-04-20", "kind": "activity", "title": "Ridge loop",
            "sport": "Running", "duration": 56, "laps": [{"seconds": 170}], "note": "Windy trail",
            "provider_id": "garmin:123456789",
            "trace": [[0, 120, 45, 35.73547, -121.75878], [12, 152, 50, 35.73548, -121.75879]]}).json
        self.post("entries", {"day": "2025-04-20", "kind": "lab", "title": "Ferritin", "unit": "ng/mL", "value": 41})
        self.post("entries", {"day": "2025-04-20", "kind": "journal", "mood": 4, "note": "Journal text"})
        self.post("ask", {"question": "Remember private preference"})
        ask = {"mode": "anthropic", "consent": True, "question": "Review this", "refs": ["entry:" + activity["id"]]}
        with patch("openhealth.services.generate", return_value="My opinion") as call:
            uid = self.post("ask", ask).json["conversation"]
            context = call.call_args.args[2]
            for term in ("Ridge loop", "Windy trail", '"seconds":170', "sample_ranges"):
                self.assertIn(term, context)
            for term in ("Ferritin", "35.73547", "-121.75878", "private preference", activity["id"], "garmin:123456789", self.secret):
                self.assertNotIn(term, context)
            self.post("ask", ask | {"question": "Unrelated chat"})
            self.assertEqual(call.call_args.kwargs["history"], [])
            self.post("ask", ask | {"question": "What went well?", "conversation": uid, "memory": True})
            self.assertIn("private preference", call.call_args.args[2])
            self.assertEqual([m["content"] for m in call.call_args.kwargs["history"]], ["Review this", "My opinion"])
            self.post("ask", ask | {"conversation": uid, "refs": []})
            self.assertEqual(call.call_args.kwargs["history"], [])
            self.assertNotIn("Windy trail", call.call_args.args[2])
            self.assertNotIn("Ferritin", call.call_args.args[2])
            self.assertNotIn("mood", call.call_args.args[2])
        self.assertNotIn("My opinion", self.c.get("/api/coach/memory.md").text)

    def test_coach_model_lookups_respect_dates_privacy_and_failure_atomicity(self):
        self.connect()
        for day, value in (("2024-03-01", 100), ("2025-06-01", 17), ("2025-09-03", 25)):
            self.post("entries", {"day": day, "kind": "lab", "title": "Ferritin", "unit": "ng/mL", "value": value})
        ask = {"mode": "anthropic", "question": "How did my labs change?", "from": "2025-01-01", "consent": True}
        lookup = json.dumps({"lookups": [{"kind": "lab", "search": "Ferritin", "order": "highest", "metric": "value"}]})
        with patch("openhealth.services.generate", return_value=lookup) as call:
            self.assertEqual(self.post("ask", ask).status_code, 422)
            self.assertNotIn("Ferritin", call.call_args.args[2])
            call.assert_called_once()
        self.assertEqual(self.c.get("/api/coach").json["conversations"], [])
        with patch("openhealth.services.generate", side_effect=[lookup, "The highest value was in September."]) as call:
            self.assertIn("September", self.post("ask", ask | {"private": True}).json["answer"])
            result = json.loads(call.call_args.args[2].split("\nUser question:")[0])["results"][0]
            self.assertEqual(result["count"], 2)
            self.assertEqual(result["value"]["mean"], 21)
            self.assertEqual(result["examples"][0]["day"], "2025-09-03")
            self.assertEqual(call.call_count, 2)

    def test_deleting_a_chat_while_waiting_for_a_model_does_not_revive_it(self):
        self.connect()
        uid = self.post("ask", {"question": "Review my week"}).json["conversation"]

        def remove(*args, **kwargs):
            with closing(store.connect(self.root)) as other:
                coach.delete_conversation(other, uid)
            return "Late reply"

        with patch("openhealth.services.generate", side_effect=remove):
            response = self.post("ask", {"conversation": uid, "mode": "anthropic", "consent": True,
                                         "question": "I prefer short workouts. How did I do?"})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.c.get("/api/coach").json["conversations"], [])
        self.assertNotIn("short workouts", self.c.get("/api/coach/memory.md").text)

    def test_model_can_select_but_not_author_a_memory_note(self):
        self.connect()
        fact = "My work schedule leaves Saturday for trail runs."
        ask = {"mode": "anthropic", "consent": True, "question": fact + " What could I do?"}
        with patch("openhealth.services.generate", return_value=json.dumps({"answer": "Consider a walk.", "remember": 1})):
            self.assertEqual(self.post("ask", ask).json["answer"], "Consider a walk.")
        with patch("openhealth.services.generate", return_value=json.dumps({"answer": "OK", "remember": "Guess"})):
            self.assertEqual(self.post("ask", ask).status_code, 502)
        self.assertEqual(self.c.get("/api/coach").json["memory"]["notes"], "- " + fact)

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
