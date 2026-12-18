import io
import json
import os
import secrets
import struct
import tempfile
import unittest
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from unittest.mock import patch
from zipfile import ZipFile

from fitdecode.utils import compute_crc

from openhealth import create_app, insights, model, portable, store


def fit_bytes():
    start = int((datetime(2026, 4, 12, 5, 30, tzinfo=UTC) - datetime(1989, 12, 31, tzinfo=UTC)).total_seconds())
    # FIT session: timestamp, start_time, sport, timer ms, distance cm, average HR, kcal.
    definition = struct.pack("<BBBH", 0x40, 0, 0, 18) + bytes([
        7, 253, 4, 0x86, 2, 4, 0x86, 5, 1, 0, 8, 4, 0x86, 9, 4, 0x86, 16, 1, 2, 11, 2, 0x84,
    ])
    payload = definition + struct.pack("<BIIBIIBH", 0, start + 1800, start, 1, 1800000, 500000, 145, 320)
    header = struct.pack("<BBHI4s", 14, 0x10, 100, len(payload), b".FIT")
    out = header + struct.pack("<H", compute_crc(header)) + payload
    return out + struct.pack("<H", compute_crc(out))


def zipped(**files):
    result = io.BytesIO()
    with ZipFile(result, "w") as archive:
        for name, body in files.items():
            archive.writestr(name, body)
    return result.getvalue()


class VaultTest(unittest.TestCase):
    headers = {"X-OpenHealth": "1"}

    def setUp(self):
        env = patch.dict(os.environ, {"OPENHEALTH_BIND": "127.0.0.1", "OPENHEALTH_OFFLINE": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.root = tempfile.TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        self.app = create_app(self.root.name, "http://localhost")
        self.app.testing = True
        self.browser = self.app.test_client()
        self.credentials = {"name": "Test", "password": secrets.token_urlsafe(24), "timezone": "America/Los_Angeles"}
        self.assertEqual(self.post("setup", self.credentials).status_code, 200)

    def post(self, path, obj):
        return self.browser.post("/api/" + path, json=obj, headers=self.headers)

    def upload(self, filename, data):
        return self.browser.post("/api/import", data={"file": (io.BytesIO(data), filename)}, headers=self.headers)

    def state(self):
        return self.browser.get("/api/state").json

    def test_vault_privacy_sample_isolation_and_restart(self):
        other = self.app.test_client()
        self.assertEqual(other.get("/api/state").status_code, 401)
        self.assertEqual(other.get("/api/export/zip").status_code, 401)
        self.assertEqual(self.post("setup", self.credentials).status_code, 409)
        self.assertEqual(self.browser.post("/api/entries", json={}).status_code, 403)
        self.assertEqual(self.browser.get("/api/state", base_url="http://not-local.example").status_code, 400)
        self.assertEqual(self.state()["items"], [])
        self.post("entries", {"kind": "memory", "day": "2026-04-10", "title": "Context", "note": "Unique private note"})
        self.assertNotIn(b"Unique private note", other.get("/api/sample").data)
        self.post("logout", {})
        self.assertEqual(self.browser.get("/api/state").status_code, 401)
        self.browser = create_app(self.root.name, "http://localhost").test_client()
        self.assertEqual(self.post("login", self.credentials).status_code, 200)
        self.assertEqual(self.state()["items"][0]["note"], "Unique private note")

    def test_setup_keeps_the_chosen_units_and_rejects_incomplete_forms(self):
        self.assertEqual(self.state()["profile"]["units"], "us")

        def fresh(**fields):
            root = tempfile.TemporaryDirectory()
            self.addCleanup(root.cleanup)
            client = create_app(root.name, "http://localhost").test_client()
            result = client.post("/api/setup", json={"password": secrets.token_urlsafe(24), **fields}, headers=self.headers)
            return result, client
        result, client = fresh(name="Test", timezone="Europe/Berlin", units="metric")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(client.get("/api/state").json["profile"] | {"runner": None},
                         model.DEFAULTS | {"name": "Test", "timezone": "Europe/Berlin", "units": "metric", "runner": None})
        self.assertEqual(fresh(timezone="UTC")[0].status_code, 400)
        self.assertEqual(fresh(name="Test", units="stone")[0].status_code, 400)
        self.assertEqual(fresh(name="Test", timezone="Mars/Olympus")[0].json["error"],
                         "Use a time zone name such as America/Los_Angeles.")

    def test_api_scope_revocation_and_cumulative_ingest(self):
        def token(scope):
            r = self.post("clients", {"name": scope, "scope": scope})
            return {"Authorization": "Bearer " + r.json["token"]}
        writer, reader = token("write"), token("read")
        phone = self.app.test_client()
        body = {"days": [{"day": "2026-04-10", "steps": 330, "rhr": 65}],
                "activities": [{"external_id": "session-1", "day": "2026-04-10", "sport": "Walking",
                                "duration": 12, "note": "Not for another app", "trace": [[1, 90, 22, 34, 23]]}]}
        def send():
            return phone.post("/api/v1/ingest", json=body, headers=writer)
        self.assertEqual(phone.get("/api/v1/days", headers=writer).status_code, 403)
        self.assertEqual(phone.post("/api/v1/ingest", json=body, headers=reader).status_code, 403)
        self.assertEqual(send().json["added"], 2)
        self.assertEqual(send().json["unchanged"], 2)
        body["days"] = [{"day": "2026-04-10", "steps": 500}]
        self.assertEqual(send().json["changed"], 1)
        self.post("entries", {"day": "2026-04-10", "kind": "lab", "title": "A", "unit": "mg", "value": 5})
        data = phone.get("/api/v1/entries", headers=reader).json
        self.assertEqual(len(data), 2)
        self.assertTrue(all(not (set(r) & {"file", "trace", "note"}) for r in data))
        daily = phone.get("/api/v1/days", headers=reader).json
        self.assertEqual([(r["steps"], r["rhr"]) for r in daily], [(500, 65)])
        self.assertEqual(phone.get("/api/state", headers=reader).status_code, 401)
        clients = self.browser.get("/api/clients").json
        self.assertNotIn("digest", clients[0])
        self.browser.delete("/api/clients/" + next(c["id"] for c in clients if c["scope"] == "write"), headers=self.headers)
        self.assertEqual(send().status_code, 401)

    def test_atomic_failure_and_original_deduplication(self):
        valid = b"day,sleep,steps\n2026-04-10,460,0\n"
        r = self.upload("partial.csv", valid + b"2026-04-11,42,-500\n")
        self.assertEqual(r.status_code, 400)
        self.assertIn("row 3", r.json["error"])
        self.assertEqual(self.state()["days"], [])
        self.assertEqual(self.state()["runs"][0]["status"], "error")
        self.assertEqual(self.upload("first.csv", valid).json["added"], 1)
        self.assertEqual(self.upload("again.csv", valid).json["unchanged"], 1)
        self.assertEqual(self.state()["file_count"], 1)
        self.assertEqual(self.state()["days"][0]["steps"], 0)
        self.assertIsNone(self.state()["days"][0].get("recovery"))
        self.assertEqual(self.upload("bad.fit", fit_bytes()[:-1]).status_code, 400)
        self.assertEqual(self.state()["file_count"], 1)

    def test_bulk_fit_tcx_merge_and_local_day_boundary(self):
        tcx = b"""<TrainingCenterDatabase xmlns="urn:test"><Activities><Activity Sport="Running">
          <Id>2026-04-12T05:30:00Z</Id><Lap><TotalTimeSeconds>1800</TotalTimeSeconds>
          <DistanceMeters>5000</DistanceMeters></Lap></Activity></Activities></TrainingCenterDatabase>"""
        data = zipped(**{"training/a.fit": fit_bytes(), "a.tcx": tcx})
        self.assertEqual(self.upload("archive.zip", data).json["added"], 2)
        self.assertEqual(self.upload("a.fit", fit_bytes()).json["unchanged"], 1)
        result = self.state()
        self.assertEqual(result["duplicates"], 1)
        self.assertEqual(result["days"][0]["day"], "2026-04-11")
        self.assertEqual(result["days"][0]["training"], 30)
        self.assertEqual(result["days"][0]["workout_km"], 5)
        self.assertEqual(result["items"][0]["avg_hr"], 145)
        self.assertEqual(len(self.browser.get("/api/entries").json), 2)

    def test_apple_health_sleep_union_and_source_selection(self):
        xml = b"""<?xml version="1.0"?><!DOCTYPE HealthData [<!ELEMENT HealthData ANY>]>
          <HealthData>
          <Record type="HKQuantityTypeIdentifierStepCount" sourceName="iPhone" value="4800" startDate="2026-04-12 10:00:00 -0700"/>
          <Record type="HKQuantityTypeIdentifierStepCount" sourceName="COROS" value="4200" startDate="2026-04-12 10:00:00 -0700"/>
          <Record type="HKQuantityTypeIdentifierOxygenSaturation" value="0.97" startDate="2026-04-12 10:00:00 -0700"/>
          <Record type="HKCategoryTypeIdentifierSleepAnalysis" value="HKCategoryValueSleepAnalysisInBed"
            startDate="2026-04-11 21:00:00 -0700" endDate="2026-04-12 09:00:00 -0700"/>
          <Record type="HKCategoryTypeIdentifierSleepAnalysis" value="HKCategoryValueSleepAnalysisAsleep"
            startDate="2026-04-11 23:00:00 -0700" endDate="2026-04-12 06:00:00 -0700"/>
          <Record type="HKCategoryTypeIdentifierSleepAnalysis" value="HKCategoryValueSleepAnalysisAsleepREM"
            startDate="2026-04-12 02:00:00 -0700" endDate="2026-04-12 03:00:00 -0700"/>
          </HealthData>"""
        data = zipped(**{"apple_health_export/export.xml": xml, "apple_health_export/export_cda.xml": b"other"})
        self.assertEqual(self.upload("health.zip", data).status_code, 200)
        [day] = self.state()["days"]
        self.assertEqual((day["day"], day["sleep"], day["rem"], day["steps"], day["spo2"]),
                         ("2026-04-12", 420, 60, 4200, 97))
        self.post("entries", {"day": day["day"], "kind": "daily", "steps": 3000})
        [day] = self.state()["days"]
        self.assertEqual((day["steps"], day["sources"]["steps"], day["sources"]["sleep"]), (3000, "Manual", "Apple Health"))

    def test_fhir_observations_and_reference_ranges(self):
        obs = {"resourceType": "Observation", "id": "example", "effectiveDateTime": "2026-02-01",
               "code": {"text": "Lab"}, "valueQuantity": {"value": 80, "unit": "mg/dL"},
               "referenceRange": [{"low": {"value": 60}, "high": {"value": 6, "unit": "mmol/L"}}]}
        self.assertEqual(self.upload("invalid.json", json.dumps(obs | {"code": None}).encode()).status_code, 400)
        data = json.dumps({"resourceType": "Bundle", "entry": [{"resource": obs}]}).encode()
        self.assertEqual(self.upload("labs.json", data).status_code, 200)
        [lab] = self.state()["items"]
        self.assertEqual((lab["title"], lab["value"], lab["low"]), ("Lab", 80, 60))
        self.assertNotIn("high", lab)

    def test_lab_drafts_are_explicit_same_day_and_unit_checked(self):
        self.post("profile", {"birth_date": "1988-06-10"})
        rows = b"""kind,day,title,value,unit
lab,2026-04-11,Albumin,4.1,g/dL
lab,2026-04-11,Creatinine,1.2,mg/dL
lab,2026-04-11,Lymphocytes,1.7,10^9/L
lab,2026-04-11,MCV,91,fL
lab,2026-04-11,MCV,92,fL
lab,2026-04-12,CRP,2,mg/L
"""
        self.assertEqual(self.upload("labs.csv", rows).status_code, 200)
        data = self.state()
        self.assertEqual(data["panel_drafts"], [
            {"day": "2026-04-12", "age": 37, "crp": .2},
            {"day": "2026-04-11", "age": 37, "albumin": 41, "creatinine": 106.08},
        ])
        self.assertFalse(any(i["kind"] == "panel" for i in data["items"]))

    def test_backup_round_trip_and_erase(self):
        self.upload("run.fit", fit_bytes())
        token = self.post("clients", {"name": "App", "scope": "both"}).json["token"]
        self.post("entries", {"kind": "journal", "day": "2026-04-11", "note": "Race day"})
        before = self.browser.get("/api/entries").json
        result = self.browser.get("/api/export/zip")
        data = result.data
        result.close()
        with ZipFile(io.BytesIO(data)) as z:
            manifest = z.read("openhealth.json").decode()
            self.assertNotIn(token, manifest)
            self.assertNotIn(self.credentials["password"], manifest)
            self.assertIn("Race day", manifest)
            self.assertIn(b"2026-04-11", z.read("daily.csv"))
        with closing(store.connect(self.root.name)) as db:
            with self.assertRaises(model.Problem):
                portable.restore(db, io.BytesIO(data))
        self.assertEqual(self.post("erase", {"password": self.credentials["password"], "confirm": "ERASE"}).status_code, 200)
        self.assertEqual(self.state()["items"], [])
        with closing(store.connect(self.root.name)) as db:
            self.assertEqual(portable.restore(db, io.BytesIO(data)), 2)
        self.assertEqual(self.browser.get("/api/entries").json, before)
        self.assertEqual(self.browser.get("/api/clients").json, [])
        sha = self.browser.get("/api/files").json[0]["sha"]
        self.assertEqual(self.browser.get("/api/files/" + sha).data, fit_bytes())

    def test_rows_from_older_versions_are_kept_but_not_shown(self):
        old = [("meal", "m1", "2026-04-10", {"title": "Oat bowl", "kcal": 340, "protein": 12, "planned": False}),
               ("journal", "2026-04-10", "2026-04-10", {"mood": 4, "note": "Long day", "energy": 2, "water": 1800,
                                                         "habits": "Walk", "goal": "Rest", "cycle": "Period"}),
               ("journal", "2026-04-09", "2026-04-09", {"water": 900, "screen": 120})]
        with closing(store.connect(self.root.name)) as db, db:
            for kind, external, day, body in old:
                db.execute("INSERT INTO entries(id,day,kind,source,external,body,updated) VALUES(?,?,?,'Manual',?,?,?)",
                           (secrets.token_hex(12), day, kind, external, store.encoded(body), store.now()))
            saved = store.get(db, "profile") | {"diet": "Vegan", "checkin_time": "08:00"}
            del saved["kcal_goal"]
            store.put(db, "profile", saved)
        data = self.state()
        self.assertEqual(data["profile"]["kcal_goal"], 1000)
        [entry] = data["items"]
        self.assertEqual({k: v for k, v in entry.items() if k not in ("id", "updated")},
                         {"kind": "journal", "day": "2026-04-10", "source": "Manual", "file": None, "mood": 4, "note": "Long day"})
        self.assertEqual(data["lifestyle"], [{"day": "2026-04-10", "sources": {}, "baseline": {}, "mood": 4}])
        self.assertIn("Mood: 4 /5", self.post("ask", {"question": "Summarize my week"}).json["answer"])
        result = self.browser.get("/api/export/zip")
        backup = result.data
        result.close()
        with ZipFile(io.BytesIO(backup)) as z:
            manifest = z.read("openhealth.json").decode()
        for kept in ("Oat bowl", '"water":900', '"cycle":"Period"'):
            self.assertIn(kept, manifest)
        self.assertEqual(self.browser.get("/api/export/json").status_code, 200)
        self.assertEqual(self.post("entries", {"kind": "journal", "day": "2026-04-09", "mood": 2}).json["outcome"], "changed")
        self.assertEqual(self.post("erase", {"password": self.credentials["password"], "confirm": "ERASE"}).status_code, 200)
        with closing(store.connect(self.root.name)) as db:
            self.assertEqual(portable.restore(db, io.BytesIO(backup)), 2)
        self.assertEqual(sorted(i["kind"] for i in self.state()["items"]), ["chat", "journal"])
        [entry] = self.browser.get("/api/entries?kind=journal").json
        self.assertEqual((entry["mood"], entry["note"], "water" in entry), (4, "Long day", False))
        self.assertEqual(self.browser.get("/api/entries?kind=meal").json, [])

    def test_schedule_and_complete_a_workout_once(self):
        plan = {"start": "2026-04-12", "weeks": 4, "goal": "Run 5K", "level": "Regular",
                "days": [0, 2, 4], "minutes": 15}
        preview = self.post("plan/training", plan).json
        self.assertEqual(len(preview), 12)
        self.assertEqual(self.state()["items"], [])
        for session in preview:
            self.assertLessEqual(session["duration"], 15)
            self.assertEqual(session["duration"], sum(b["minutes"] for b in session["blocks"]))
            self.assertIn(datetime.fromisoformat(session["day"]).weekday(), plan["days"])
        self.assertEqual(self.post("plan/training", plan | {"save": True}).json, preview)
        self.assertEqual(self.post("plan/training", plan | {"save": True}).status_code, 409)
        scheduled = self.state()["items"][0]
        data = {"day": scheduled["day"], "kind": "activity", "sport": "Running", "duration": 14,
                "scheduled_id": scheduled["id"]}
        self.assertEqual(self.post("entries", data).status_code, 200)
        self.assertEqual(self.post("entries", data).status_code, 409)
        self.assertEqual(self.state()["days"][0]["training"], 14)
        self.assertEqual(self.post("plan/delete", {"plan": scheduled["plan"]}).json["removed"], 11)

    def test_model_preview_is_not_regenerated_when_saved(self):
        slot = {"title": "Circuit", "note": "Rest as needed", "steps": [{"label": "Squat", "sets": 2, "reps": 10}]}
        data = {"start": "2026-04-12", "weeks": 1, "goal": "Strength", "level": "New", "days": [0, 3], "minutes": 30,
                "model": "ollama"}
        with patch.dict(os.environ, {"OPENHEALTH_AI_PROVIDER": "ollama"}), \
                patch("openhealth.services.ollama", return_value=json.dumps({"slots": [slot] * 2})) as ask:
            preview = self.post("plan/training", data).json
            self.assertEqual(preview[0]["title"], slot["title"])
            saved = self.post("plan/training", data | {"preview": preview, "save": True})
        ask.assert_called_once()
        self.assertEqual(saved.json, preview)
        self.assertEqual([i["blocks"] for i in self.state()["items"]], [[{"label": "Squat", "sets": 2, "reps": 10, "kg": 0}]] * 2)

    def test_offline_mode_and_scope_of_coach(self):
        self.post("entries", {"kind": "memory", "day": "2026-04-01", "title": "Goal", "note": "Trail preference"})
        self.post("entries", {"kind": "record", "day": "2026-04-01", "title": "Private note", "note": "Unshared data"})
        self.post("entries", {"kind": "daily", "day": "2024-04-02", "steps": 1000})
        self.post("entries", {"kind": "daily", "day": "2026-04-02", "steps": 2000})
        with patch("requests.request") as network:
            answer = self.post("ask", {"question": "How many steps?"}).json["answer"]
            self.assertIn("1500 steps", answer)
            self.assertEqual(self.post("research", {"query": "exercise"}).status_code, 409)
            self.assertEqual(self.post("coros/authorize", {"region": "eu"}).status_code, 409)
            network.assert_not_called()
        with patch.dict(os.environ, {"OPENHEALTH_AI_PROVIDER": "ollama"}), \
                patch("openhealth.services.ollama", return_value="Response") as ask:
            for consent in (False, True):
                self.post("ask", {"question": "Goals?", "mode": "ollama", "memory": consent})
                prompt = ask.call_args.args[1]
                self.assertEqual("Trail preference" in prompt, consent)
                self.assertNotIn("Unshared data", prompt)


class ScoreTest(unittest.TestCase):
    def test_movement_estimate_excludes_today_gaps_and_mixed_sources(self):
        days = [{"day": (date(2026, 1, 1) + timedelta(days=i)).isoformat(), "steps": 5000 + i * 1000,
                 "sources": {"steps": "COROS"}} for i in range(8)]
        p = {"birth_date": "1985-01-15"}
        [report] = insights.movement_history(days, p, "2026-01-08")
        self.assertEqual((report["day"], report["age"], report["peak"]), ("2026-01-07", 40, 11000))
        self.assertAlmostEqual(report["sd"], 2160.2)
        self.assertAlmostEqual(report["movement_age"], 37.4)
        self.assertFalse(insights.movement_history(days, {}, "2026-01-09"))
        self.assertFalse(insights.movement_history(days[:3] + days[4:], p, "2026-01-09"))
        days[1]["sources"]["steps"] = "Apple Health"
        self.assertFalse(insights.movement_history(days, p, "2026-01-09"))
        days[1].update(steps=0, sources={"steps": "COROS"})
        self.assertFalse(insights.movement_history(days, p, "2026-01-09"))

    def test_recovery_requires_a_same_source_history_and_respects_source_values(self):
        rows = [{"day": f"2026-03-{i:02}", "kind": "daily", "source": "COROS", "sleep": 480,
                 "hrv": 60, "rhr": 50, "steps": 9000} for i in range(1, 7)]
        rows[4]["source"] = "Apple Health"
        rows[5].update(recovery=35, stress=0)
        days = insights.summarize(rows, model.DEFAULTS)[0]
        self.assertNotIn("recovery", days[2])
        self.assertEqual(days[3]["recovery"], 86)
        self.assertNotIn("recovery", days[4])
        self.assertEqual(days[5]["recovery"], 35)
        self.assertNotIn("energy", days[3])
        self.assertLess(days[5]["energy"], 35)

    def test_panel_requires_complete_measurements_and_positive_crp(self):
        panel = dict(albumin=43, creatinine=75, glucose=5.1, crp=.1, lymph=30, mcv=90, rdw=13, alp=60, wbc=5.5, age=40)
        self.assertAlmostEqual(insights.pheno_age(model.clean("panel", panel)), 32.8)
        for bad in ({"crp": 0}, {"creatinine": None}, {"age": 15}, {"albumin": "NaN"}):
            with self.assertRaises(model.Problem):
                model.clean("panel", panel | bad)
