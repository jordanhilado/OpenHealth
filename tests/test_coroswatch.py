"""The COROS Watch source: daily decoding, syncing through a simulated watch, and the relay for a remote server."""

import asyncio
import json
import os
import secrets
import struct
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from openhealth import connectors, create_app, store
from openhealth.corosble import bridge, daily, protocol, sync
from test_connectors import RunNow
from test_corosble import PRIVATE, FakeWatch, Keys, record, sport_file

ZONE = timezone(timedelta(hours=-7))
DAY = datetime(2026, 12, 10, tzinfo=ZONE)  # Local midnight of the day the wearer walks; they wake on the 11th.
NAME = "COROS PACE 3 TEST"


def at(hours, minutes=0):
    return int((DAY + timedelta(hours=hours, minutes=minutes)).timestamp())


def device(seconds):
    return seconds - protocol.MOBILE_EPOCH


def pages(records, file_type=1):
    """Records laid out on numbered 4 KB pages, as the watch writes a file."""
    out, number, rows = b"", 1, list(records)
    while rows or not out:
        body = bytes.fromhex("ef03") + b"\xa5\x5a\x00" + bytes([file_type, 1]) + struct.pack("<I", number) + b"\x04\x02\x09\x00\x00"
        while rows and len(body) + len(rows[0]) <= protocol.PAGE:
            body += rows.pop(0)
        out += body + bytes(protocol.PAGE - len(body))
        number += 1
    return out


def minute(when, bpm):
    return record(1, (device(when) // 60).to_bytes(3, "little") + bytes([bpm, 0x10]))


def slot(when, steps, small_calories):
    start = device(when) // 60
    return record(2, start.to_bytes(3, "little") + (start + 5).to_bytes(3, "little") + bytes([40])
                  + struct.pack("<I", steps << 20 | small_calories * 4))


def sleep_event(when, status):
    return record(4, struct.pack("<IB", device(when), status))


def hrv(when, rmssd, breaths):
    field = (rmssd << 3 | int(breaths * 1000) << 73).to_bytes(30, "little")
    return record(8, bytes([1]) + struct.pack("<Ib", device(when), -28) + field)


def stress(when, value):
    return record(8, bytes([4]) + struct.pack("<Ib", device(when), -28) + bytes([value]) + bytes(14))


def zone_record(when):
    return record(0, struct.pack("<Ib", device(when), -28))


def pulse(when):
    """What the wearer's heart did: calm by day, low in deep sleep, and lower still in a moment awake at night."""
    if at(26) <= when < at(26, 10):
        return 40
    if at(24, 30) <= when < at(26):
        return 44 if when == at(25) else 48
    return 52 if when >= at(23) else 60 + when // 60 % 7


def day_and_night(start=at(0), end=at(31), batched=False):
    """Midnight to 7 am the next day: a walk through the afternoon, then a night's sleep.
    `batched` writes the night as one record after waking, as a PACE 3 does."""
    rows = [zone_record(start)]
    for when in range(start, end, 60):
        rows.append(minute(when, pulse(when)))
        if when % 300 == 0 and at(8) <= when < at(20):
            rows.append(slot(when, 50, 2500))
    events = [(at(23), 0xFA), (at(23), 3), (at(24, 30), 4), (at(26), 1), (at(26, 10), 3), (at(29), 5), (at(30, 30), 0xFB)]
    if batched:
        rows.append(record(15, bytes([len(events), 3, 0, 0, 0, 0])
                           + b"".join(struct.pack("<IB", device(when), status) for when, status in events)))
    else:
        rows += [sleep_event(when, status) for when, status in events if start <= when < end]
    rows += [row for when, row in ((at(24), hrv(at(24), 60, 14)), (at(27), hrv(at(27), 70, 15)), (at(30), hrv(at(30), 81, 13)),
                                   (at(10), stress(at(10), 20)), (at(15), stress(at(15), 30))) if start <= when < end]
    return pages(rows)


class Daily(unittest.TestCase):
    def test_a_day_and_the_night_after(self):
        days = daily.days(daily.read(day_and_night()))
        walked, woke = days["2026-12-10"], days["2026-12-11"]
        self.assertEqual((walked["steps"], walked["kcal"], walked["stress"]), (7200, 360, 25))
        self.assertEqual(walked["step_hours"], [None] * 8 + [600] * 12 + [None] * 4)
        self.assertIn("hr", walked)
        self.assertEqual({k: woke[k] for k in ("sleep", "deep", "rem", "light", "awake")},
                         {"sleep": 440, "deep": 90, "rem": 90, "light": 260, "awake": 10})
        # The lowest pulse of the night came while awake, so it is not the sleeping minimum.
        self.assertEqual((woke["sleep_hr_min"], woke["hrv"], woke["respiration"]), (44, 70, 14.0))
        self.assertNotIn("hr", woke)
        self.assertNotIn("steps", woke)

    def test_hrv_taken_while_settling_counts_towards_the_night(self):
        early = pages([zone_record(at(20)), hrv(at(20), 300, 14), hrv(at(22, 10), 100, 14)])
        woke = daily.days(daily.merge(daily.read(day_and_night()), daily.read(early)))["2026-12-11"]
        self.assertEqual(woke["hrv"], (60 + 70 + 81 + 100) // 4)  # 10:10 pm counts; 8 pm, three hours ahead, does not.

    def test_a_night_written_as_one_record(self):
        apart, together = daily.days(daily.read(day_and_night())), daily.days(daily.read(day_and_night(batched=True)))
        self.assertEqual(apart, together)
        self.assertEqual(together["2026-12-11"]["sleep"], 440)
        # A record whose length does not fit its count is left alone.
        odd = pages([zone_record(at(0)), record(15, bytes([9, 3, 0, 0, 0, 0]) + struct.pack("<IB", device(at(23)), 0xFA))])
        self.assertEqual(daily.read(odd)["sleep"], {})
        # The phone restarted the file at 3 am: the night is still whole, but its pulse and HRV readings are not.
        late = daily.days(daily.read(day_and_night(start=at(27), batched=True)))["2026-12-11"]
        self.assertEqual((late["sleep"], late["deep"]), (440, 90))
        self.assertNotIn("hrv", late)
        self.assertNotIn("sleep_hr_min", late)
        self.assertNotIn("sleep", daily.days(daily.read(day_and_night(start=at(27)))).get("2026-12-11", {}))
        kept = daily.merge(daily.read(day_and_night(start=at(27), batched=True)), daily.read(day_and_night(start=at(30, 40))))
        self.assertEqual(daily.days(kept)["2026-12-11"]["sleep"], 440)

    def test_a_file_the_phone_restarted_is_joined_to_the_read_before(self):
        before, after = daily.read(day_and_night(end=at(23, 30))), daily.read(day_and_night(start=at(23, 35)))
        alone = daily.days(after)
        self.assertNotIn("sleep", alone.get("2026-12-11", {}))  # The night's start was in the earlier file.
        self.assertNotIn("steps", alone.get("2026-12-10", {}))
        joined = daily.days(daily.merge(before, after))
        self.assertEqual((joined["2026-12-11"]["sleep"], joined["2026-12-10"]["steps"]), (440, 7200))
        # What the phone took between two reads is gone: no night and no step total are made up across the gap.
        late = daily.read(day_and_night(start=at(25)))
        broken = daily.days(daily.merge(daily.read(day_and_night(end=at(23, 30))), late))
        self.assertNotIn("sleep", broken.get("2026-12-11", {}))
        self.assertNotIn("steps", broken.get("2026-12-10", {}))

    def test_the_watch_count_carries_a_day_that_starts_part_way(self):
        afternoon = daily.read(day_and_night(start=at(14), end=at(22)))
        self.assertNotIn("steps", daily.days(afternoon).get("2026-12-10", {}))
        # Read at 4 pm with 4,000 steps on the watch; the readings then run unbroken to the end of the day.
        evening = daily.read(day_and_night(start=at(14), end=at(31)))
        counted = daily.days(evening, {"2026-12-10": [at(16), 4000, 200]})["2026-12-10"]
        self.assertEqual((counted["steps"], counted["kcal"]), (4000 + 4 * 600, 200 + 120))
        self.assertNotIn("step_hours", counted)
        self.assertNotIn("hr", counted)
        # With the day's end not covered, an old count is no total.
        self.assertNotIn("steps", daily.days(daily.merge(afternoon, daily.read(day_and_night(start=at(25)))),
                                             {"2026-12-10": [at(16), 4000, 200]}).get("2026-12-10", {}))
        # A count read just now stands for today, even with no history file at all.
        self.assertEqual(daily.days(daily.read(b""), {"2026-12-10": [at(16), 4000, 200]}, at(16))["2026-12-10"],
                         {"steps": 4000, "kcal": 200})

    def test_damaged_input_is_ignored(self):
        empty = daily.read(b"")
        self.assertEqual(daily.days(empty), {})
        self.assertEqual(daily.days(daily.read(os.urandom(9000))), {})
        forged = pages([zone_record(at(0)), sleep_event(at(1), 0xFA), sleep_event(at(2), 3), sleep_event(at(1) + 90 * 86400, 0xFB)])
        self.assertEqual(daily.sleeps(daily.read(forged)), [])


def activity(start, offset, complete=True, **more):
    """One decoded activity, as the activity decoder hands it over."""
    return {"start": start, "end": start + 1800, "sport": "Run", "seconds": 1800, "elapsed": 1815, "distance": 5000.0,
            "avg_hr": 150, "max_hr": 171, "kcal": 320, "ascent": 12, "descent": 9, "cadence": 172, "power": None,
            "stats": {"training_load": 96, "aerobic_te": 2.7, "vo2max": 65},
            "laps": [{"start": 0, "seconds": 900, "distance": 2500.0, "avg_hr": 148}],
            "samples": [[i * 10, 140 + i % 9, 30.0, None, None, i * 28.0, 2.8, None, True, None, 172, None] for i in range(180)],
            "complete": complete, "offset": offset, "end_offset": offset + 900} | more


class Gather(Keys, unittest.TestCase):
    def setUp(self):
        sync.SETTLE = 0
        recent = patch.object(sync, "RECENT", 2 * protocol.PAGE)
        recent.start()
        self.addCleanup(recent.stop)

    def gather(self, watch, state=None):
        return asyncio.run(sync.gather(watch, sync.Signer(self.key()), state or {}))

    def test_first_read_takes_the_newest_activities_and_the_next_resumes(self):
        store_file = sport_file(pages=6, blank=26)
        watch = FakeWatch(self.private.public_key(), {5: day_and_night(), 14: store_file})
        first = self.gather(watch)
        self.assertTrue(watch.signed)
        self.assertFalse(watch.acknowledged)  # Nothing is marked as synced: the phone app still gets everything.
        self.assertEqual((first["today"]["steps"], first["daily"]), (8040, day_and_night()))
        self.assertEqual((first["sport_base"], first["sport_from"]), (1069, 4 * protocol.PAGE))
        self.assertEqual(first["sport"], store_file[4 * protocol.PAGE:6 * protocol.PAGE])
        self.assertEqual((first["notes"], first["sport_cut"]), ([], False))
        # A page was written since. The next read starts where the first was told to, without searching again.
        watch.files[14] = sport_file(pages=7, blank=25)
        watch.requests.clear()
        again = self.gather(watch, {"base": 1069, "cursor": 5 * protocol.PAGE})
        self.assertEqual((again["sport_from"], len(again["sport"])), (5 * protocol.PAGE, 2 * protocol.PAGE))
        self.assertEqual([offset for index, offset in watch.requests if index == 14],
                         [0, 5 * protocol.PAGE, 6 * protocol.PAGE, 7 * protocol.PAGE])

    def test_a_store_that_started_over_is_searched_again(self):
        watch = FakeWatch(self.private.public_key(), {5: b"", 14: sport_file(pages=3, blank=5)})
        out = self.gather(watch, {"base": 500, "cursor": 6 * protocol.PAGE})
        self.assertEqual((out["sport_from"], len(out["sport"]), out["daily"]), (protocol.PAGE, 2 * protocol.PAGE, b""))
        # A cursor past what is written falls back the same way.
        out = self.gather(watch, {"base": 1069, "cursor": 5 * protocol.PAGE})
        self.assertEqual((out["sport_from"], len(out["sport"])), (protocol.PAGE, 2 * protocol.PAGE))

    def test_the_place_is_kept_when_the_watch_drops_its_oldest_pages(self):
        # Two old pages are gone, so the page the last read stopped on (number 1072) now sits one page in.
        watch = FakeWatch(self.private.public_key(), {5: b"", 14: sport_file(pages=5, blank=4)[2 * protocol.PAGE:]})
        out = self.gather(watch, {"base": 1069, "cursor": 3 * protocol.PAGE})
        self.assertEqual((out["sport_base"], out["sport_from"], len(out["sport"])), (1071, protocol.PAGE, 2 * protocol.PAGE))
        self.assertEqual([offset for index, offset in watch.requests if index == 14],
                         [0, protocol.PAGE, 2 * protocol.PAGE, 3 * protocol.PAGE])

    def test_a_read_cut_short_keeps_whole_pages(self):
        watch = FakeWatch(self.private.public_key(), {5: day_and_night(), 14: sport_file(pages=6)})
        watch.lose = [[14, 5 * protocol.PAGE, 0]] * sync.RETRIES
        out = self.gather(watch, {"base": 1069, "cursor": 3 * protocol.PAGE})
        self.assertEqual((out["sport_from"], len(out["sport"]), out["sport_cut"]), (3 * protocol.PAGE, 2 * protocol.PAGE, True))
        self.assertIn("Activities read in part", out["notes"][0])

    def test_another_accounts_watch_is_left_alone(self):
        watch = FakeWatch(self.other.public_key(), {5: day_and_night(), 14: sport_file()})
        with self.assertRaises(Exception) as caught:
            self.gather(watch)
        self.assertEqual(type(caught.exception).__name__, "AccountError")
        self.assertEqual(watch.requests, [])


    def test_only_the_watch_read_before_is_ever_opened(self):
        async def scan(seconds):
            return [("device", "COROS PACE 3 OTHER", -50)]

        async def none():
            return []
        with patch("openhealth.corosble.session.scan", scan), patch("openhealth.corosble.session.held", none), \
                patch("openhealth.corosble.session.BleakLink", side_effect=AssertionError("opened a link")):
            with self.assertRaises(sync.Away):
                asyncio.run(sync.reach(NAME))


class App(Keys, unittest.TestCase):
    def setUp(self):
        sync.SETTLE = 0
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
        self.c.post("/api/profile", json={"timezone": "America/Phoenix"}, headers=self.headers)
        self.read = at(31)
        self.decoded = [activity(at(17), 0)]
        decode = patch("openhealth.corosble.sport.decode", lambda data: list(self.decoded))
        decode.start()
        self.addCleanup(decode.stop)

    def payload(self, **more):
        return {"read": self.read, "notes": [], "device": {"model": "COROS PACE 3", "battery": "81"},
                "today": {"steps": 900, "kcal": 40, "month": 12, "day": 11},
                "daily": day_and_night(), "sport": sport_file(pages=3), "sport_from": 4 * protocol.PAGE, "sport_base": 1069} | more

    def connect(self, bluetooth=True, **found):
        def read_watch(key, hour24, state, name=None):
            if isinstance(found.get("fail"), Exception):
                raise found["fail"]
            return self.payload(**found), NAME
        with patch("openhealth.corosble.account.login", return_value=self.reply()) as login, \
                patch("openhealth.threading.Thread", RunNow), \
                patch.object(sync, "bluetooth", return_value=bluetooth), patch.object(sync, "read_watch", read_watch):
            reply = self.c.post("/api/connectors/coroswatch/connect", headers=self.headers,
                                json={"email": "runner@example.com", "password": "not-kept", "region": "us"})
        self.assertEqual(login.call_args.args[:3], ("runner@example.com", "not-kept", "us"))
        return reply

    def state(self):
        data = self.c.get("/api/state").json
        return data, next(c for c in data["connectors"] if c["id"] == "coroswatch")

    def test_the_demo_says_which_source_is_experimental(self):
        with tempfile.TemporaryDirectory() as folder:
            demo = create_app(folder, "http://localhost").test_client().get("/api/sample").json
        self.assertEqual([c["id"] for c in demo["connectors"] if c["experimental"]], ["coroswatch"])

    def test_connect_reads_the_watch_and_files_what_it_holds(self):
        self.assertEqual(self.connect().json, {"connected": True, "scheduled": True})
        with patch.object(sync, "bluetooth", return_value=True):
            data, card = self.state()
        self.assertTrue(card["connected"] and card["bluetooth"] and card["experimental"])
        self.assertEqual((card["device"]["model"], card["poll"]["status"], card["config"]["watch"]), ("COROS PACE 3", "success", NAME))
        days = {d["day"]: d for d in data["days"]}
        self.assertEqual((days["2026-12-10"]["steps"], days["2026-12-11"]["sleep"], days["2026-12-11"]["hrv"]), (7200, 440, 70))
        self.assertEqual(days["2026-12-11"]["steps"], 900)  # Today, from the watch's own count.
        run = next(i for i in data["items"] if i["kind"] == "activity")
        self.assertEqual((run["source"], run["day"], run["time"], run["sport"], run["distance"], run["avg_hr"]),
                         ("COROS Watch", "2026-12-10", "17:00:00", "Run", 5, 150))
        self.assertEqual((run["load"], run["stats"], len(run["laps"])), (96, {"aerobic_te": 2.7}, 1))
        with closing(store.connect(self.dir.name)) as db:
            saved = {row["key"]: row["value"] for row in db.execute("SELECT key,value FROM settings WHERE key LIKE 'conn:coroswatch:%'")}
            files = [row["name"] for row in db.execute("SELECT name FROM files WHERE category='COROS Watch'")]
            watch_state = store.get(db, "conn:coroswatch:state")
        # The key is sealed, the password is not kept anywhere, and both raw files are archived.
        self.assertNotIn("not-kept", str(saved))
        self.assertNotIn("PRIVATE KEY", str(saved))
        self.assertNotIn(str(self.key()["private"])[:40], str(saved))
        self.assertEqual(len(files), 2)
        # The last page is still being written, so the next read starts on it.
        self.assertEqual((watch_state["base"], watch_state["cursor"]), (1069, 6 * protocol.PAGE))

    def test_later_syncs_resume_and_repeat_nothing(self):
        self.connect()
        # The read now starts on the page where the first run ended, so that run is seen again without its start.
        self.decoded = [activity(at(17), 0, partial=True, distance=900.0),
                        activity(at(29), 2 * protocol.PAGE + 40, complete=False, end=at(29) + 600)]
        self.read = at(31) + 600
        collected = {}

        def read_watch(key, hour24, state, name=None):
            collected.update(state=state, name=name)
            return self.payload(), NAME
        with patch.object(sync, "bluetooth", return_value=True), patch.object(sync, "read_watch", read_watch), \
                patch("openhealth.threading.Thread", RunNow):
            self.assertEqual(self.c.post("/api/connectors/coroswatch/sync", headers=self.headers, json={}).status_code, 202)
        self.assertEqual((collected["state"]["cursor"], collected["name"]), (6 * protocol.PAGE, NAME))
        data, card = self.state()
        self.assertEqual((card["poll"]["added"], card["poll"]["status"]), (0, "success"))
        self.assertEqual([i["distance"] for i in data["items"] if i["kind"] == "activity"], [5])
        with closing(store.connect(self.dir.name)) as db:
            # An activity still being recorded holds the cursor at its first page until it is finished.
            self.assertEqual(store.get(db, "conn:coroswatch:state")["cursor"], 6 * protocol.PAGE)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM files WHERE category='COROS Watch'").fetchone()[0], 2)
            # So does an old one whose end a read that was cut short never reached; a finished read lets it go.
            connector, key = connectors.get("coroswatch"), (Path(self.dir.name) / "vault.key").read_bytes()
            self.decoded = [activity(at(17), 0), activity(at(-200), protocol.PAGE + 40, complete=False)]
            connector.receive(db, key, self.payload(sport_cut=True))
            self.assertEqual(store.get(db, connector.state_key)["cursor"], 5 * protocol.PAGE)
            connector.receive(db, key, self.payload())
            self.assertEqual(store.get(db, connector.state_key)["cursor"], 6 * protocol.PAGE)

    def test_a_watch_that_is_away(self):
        self.connect(fail=sync.Away())
        data, card = self.state()
        self.assertEqual(card["poll"]["status"], "error")  # Asked for by the owner, so the reason is on record.
        self.assertIn("phone", card["poll"]["detail"])
        runs = len(data["runs"])
        connector, looked = connectors.get("coroswatch"), []
        key = (Path(self.dir.name) / "vault.key").read_bytes()

        def read_watch(*args):
            looked.append(args)
            raise sync.Away() if len(looked) == 1 else sync.Blocked()
        with closing(store.connect(self.dir.name)) as db, patch.object(sync, "bluetooth", return_value=True), \
                patch.object(sync, "read_watch", read_watch):
            # Unasked, a watch that is away is nothing to report, and the next look waits its turn.
            self.assertIsNone(connector.poll(db, key, None, None, background=True))
            self.assertIsNone(connector.poll(db, key, None, None, background=True))
            self.assertEqual((len(looked), len(self.state()[0]["runs"])), (1, runs))
            # Once the system has refused Bluetooth, only the owner's own request tries again.
            with db:
                store.put(db, connector.state_key, {})
            self.assertIsNone(connector.poll(db, key, None, None, background=True))
            with db:
                store.put(db, connector.state_key, store.get(db, connector.state_key) | {"looked": None})
            self.assertIsNone(connector.poll(db, key, None, None, background=True))
            self.assertEqual(len(looked), 2)
            with self.assertRaises(sync.Blocked):
                connector.poll(db, key, None, None)
        self.assertIn("Terminal", self.state()[1]["poll"]["detail"])

    def test_the_read_runs_in_a_process_of_its_own(self):
        done = lambda code, out="": SimpleNamespace(returncode=code, stdout=out)
        reply = json.dumps({"payload": sync.pack(self.payload()), "watch": NAME})
        with patch("subprocess.run", return_value=done(0, "noise\n" + reply + "\n")) as started:
            payload, label = sync.read_watch(self.key(), False, {"base": 7, "cursor": 4096, "counts": {}}, NAME)
        self.assertEqual((payload["daily"], label), (day_and_night(), NAME))
        sent = json.loads(started.call_args.kwargs["input"])
        self.assertEqual((sent["state"], sent["name"]), ({"base": 7, "cursor": 4096}, NAME))
        self.assertNotIn(self.key()["private"][:40], " ".join(started.call_args.args[0]))  # Not on the command line.
        for result, expected in ((done(0, json.dumps({"error": "x", "away": True})), sync.Away),
                                 (done(-6), sync.Blocked), (done(1, "Traceback"), sync.Problem)):
            with patch("subprocess.run", return_value=result), self.assertRaises(expected):
                sync.read_watch(self.key(), False, {})

    def test_a_server_without_bluetooth_waits_for_another_computer(self):
        self.assertEqual(self.connect(bluetooth=False).json, {"connected": True, "scheduled": False})
        with patch.object(sync, "bluetooth", return_value=False):
            data, card = self.state()
            self.assertEqual((card["bluetooth"], card["poll"]), (False, None))
            reply = self.c.post("/api/connectors/sync", headers=self.headers, json={})
            self.assertEqual((reply.status_code, "openhealth watch" in reply.json["error"]), (409, True))
            self.assertIsNone(self.state()[1]["poll"])

    def test_disconnect_forgets_the_key_and_keeps_the_data(self):
        self.connect()
        self.c.post("/api/connectors/coroswatch/disconnect", headers=self.headers, json={})
        data, card = self.state()
        self.assertFalse(card["connected"])
        self.assertTrue([i for i in data["items"] if i["source"] == "COROS Watch"])
        with closing(store.connect(self.dir.name)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM settings WHERE key LIKE 'conn:coroswatch:%'").fetchone()[0], 0)

    def token(self, scope="both"):
        reply = self.c.post("/api/clients", json={"name": f"watch {scope}", "scope": scope}, headers=self.headers)
        return reply.json["token"]

    def relay(self, token):
        """The command's connection to the server, carried by the test client instead of the network."""
        server = bridge.Server("https://health.example", token)

        def call(method, path, body=None):
            reply = self.c.open(path, method=method, json=body, headers={"Authorization": f"Bearer {token}"})
            if reply.status_code != 200:
                raise bridge.Problem(reply.json["error"], reply.status_code)
            return reply.json
        server.call = call
        return server

    def test_another_computer_reads_the_watch_for_a_server_that_holds_the_key(self):
        self.connect(bluetooth=False)
        watch = FakeWatch(self.private.public_key(), {5: day_and_night(), 14: sport_file(pages=3)})
        sent = []
        server = self.relay(self.token())
        call = server.call
        server.call = lambda method, path, body=None: sent.append((path, body)) or call(method, path, body)

        async def reach(name=None, seconds=0):
            watch.close = lambda: asyncio.sleep(0)
            return watch, NAME
        with patch.object(sync, "reach", reach), patch("time.time", return_value=self.read):
            label, result = asyncio.run(bridge.once(server))
        self.assertTrue(watch.signed)
        self.assertEqual((label, result["status"], result["added"]), (NAME, "success", 3))
        self.assertNotIn("private", str(sent))  # The key never leaves the server.
        data, card = self.state()
        self.assertEqual((card["device"], card["config"]["watch"]), (None, NAME))
        self.assertEqual({d["day"]: d for d in data["days"]}["2026-12-11"]["sleep"], 440)

    def test_the_relay_is_refused_without_the_right_token_or_a_fresh_sign_in(self):
        self.connect(bluetooth=False)
        for scope in ("read", "write"):
            headers = {"Authorization": f"Bearer {self.token(scope)}"}
            self.assertEqual(self.c.get("/api/v1/watch", headers=headers).status_code, 403)
            self.assertEqual(self.c.post("/api/v1/watch/sign", headers=headers, json={}).status_code, 403)
        headers = {"Authorization": f"Bearer {self.token()}"}
        base = bytes.fromhex(self.c.get("/api/v1/watch", headers=headers).json["base"])
        challenge = bytes([5]) + bytes(8) + bytes([5, 0]) + b"\x11\x22\x33\x44" + bytes(2)
        sign = lambda first, second: self.c.post("/api/v1/watch/sign", headers=headers,
                                                 json={"base": first.hex(), "challenge": second.hex()})
        self.assertEqual(sign(base, challenge).status_code, 200)
        # A first message this server did not issue (one that would pair or reset the watch), or an old one.
        self.assertEqual(sign(base[:16] + b"\x00", challenge).status_code, 409)
        with patch("time.time", return_value=__import__("time").time() + 600):
            self.assertEqual(sign(base, challenge).status_code, 409)
        # A challenge from a watch that holds another key is not signed: a wrong signature would erase its key.
        self.assertEqual(sign(base, challenge[:7] + b"\x01\x02" + challenge[9:]).status_code, 409)
        self.assertEqual(self.c.get("/api/v1/watch").status_code, 401)
        # What is uploaded is checked before anything is filed.
        good = sync.pack(self.payload(read=int(__import__("time").time())))
        for bad in ({}, good | {"read": "soon"}, good | {"read": 5}, good | {"sport": "***"}, good | {"sport_from": -4096},
                    good | {"today": {"steps": "many"}}, good | {"device": 7}):
            self.assertEqual(self.c.post("/api/v1/watch", headers=headers, json=bad).status_code, 400, bad.keys())
        self.assertEqual(self.state()[1]["poll"], None)

    def test_the_command_only_talks_to_a_server_over_https(self):
        for address in ("http://health.example", "ftp://health.example", "http://10.0.0.5:8080"):
            with self.assertRaises(bridge.Problem):
                bridge.Server(address, "token")
        self.assertEqual(bridge.Server("health.example", "token").root, "https://health.example")
        self.assertEqual(bridge.Server("http://localhost:8080/", "token").root, "http://localhost:8080")


if __name__ == "__main__":
    unittest.main()
