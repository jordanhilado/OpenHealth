"""Sport-record decoding, on files built here. No watch, no network, and no recorded data."""

import itertools
import json
import random
import struct
import unittest
from unittest import mock

from openhealth.corosble import protocol, sport

NOW = 1_797_000_000  # When the first activity in these files starts.
PAGE = protocol.PAGE


def when(seconds, start=NOW):
    return start + seconds - protocol.MOBILE_EPOCH


def record(kind, body):
    if kind < 8 and len(body) < 16:
        return bytes([kind << 1 | len(body) << 4]) + body
    return struct.pack("<H", 1 | (kind & 7) << 1 | (len(body) & 15) << 4 | kind >> 3 << 8 | len(body) >> 4 << 10) + body


def page(records, number=1, start=None, device_sport=0, index=0):
    """One 4 KB page: its marker, the page start a PACE 3 writes (when `start` is given), then the records."""
    marker = b"\xa5\x5a\x00\x05\x01" + struct.pack("<I", number) + b"\x04\x02\x09\x00\x00"
    opening = [] if start is None else [record(7, struct.pack("<IB2xH", when(0, start), device_sport, index) + bytes(12))]
    data = bytes.fromhex("ef03") + marker + b"".join(opening + records)
    return data + bytes(PAGE - len(data))


def split(records, room=400):
    """The records in order, in groups of at most `room` bytes."""
    groups = [[]]
    for item in records:
        if groups[-1] and sum(map(len, groups[-1])) + len(item) > room:
            groups.append([])
        groups[-1].append(item)
    return groups


def sport_file(records, start=NOW, device_sport=0, room=400, index=0):
    """Pages holding the records. `start` None leaves out the page starts, the form CorosLink reads."""
    return b"".join(page(group, 7 + i, start, device_sport, index + i) for i, group in enumerate(split(records, room)))


def event(kind, size, *fields):
    """An event record: its kind, then `size` bytes with (offset, struct format, value) fields set."""
    info = bytearray(size)
    for at, form, value in fields:
        struct.pack_into("<" + form, info, at, value)
    return record(4, bytes([kind]) + bytes(info))


def series(channel, width, since, interval, values, start=NOW):
    """A fixed-width series: the record that opens it, then its values 40 to a record, most significant bit first."""
    out = [record(1, bytes([channel, width << 1]) + struct.pack("<IB", when(since, start), interval) + bytes(4))]
    for at in range(0, len(values), 40):
        part = [value & (1 << width) - 1 for value in values[at:at + 40]]
        bits = sum(value << (len(part) - 1 - i) * width for i, value in enumerate(part)) << -len(part) * width % 8
        out.append(record(1, bytes([channel, len(part) << 1 | 1]) + bits.to_bytes((len(part) * width + 7) // 8, "big")))
    return out


def track(since, count, start=NOW):
    """A GPS fix, then `count` - 1 steps of +10 latitude and -5 longitude (1e-7 degrees) a second."""
    zigzag = lambda delta: -delta - 1 << 1 | 1 if delta < 0 else delta << 1
    fix = struct.pack("<IiiBH", when(since, start), 200_000_000 - 5 * since, 100_000_000 + 10 * since, 1, 0x60)
    return [record(0, fix)] + [record(0, (zigzag(-5) | zigzag(10) << 12).to_bytes(3, "little"))] * (count - 1)


def packed(channel, since, interval, values, size=1, group=0, width=0):
    """A delta-packed series record. Width 0 stores each sample whole; another width stores zigzag deltas in it."""
    flags = size.bit_length() - 1 | group << 11
    if width:
        fields = [(6, max(values[0].bit_length(), 1) - 1), (max(values[0].bit_length(), 1), values[0])]
        fields += [(width, 2 * (b - a) if b >= a else 2 * (a - b) - 1) for a, b in zip(values, values[1:])]
        number = position = 0
        for bits, value in fields:
            number |= value << position
            position += bits
        flags, data = flags | width - 1 << 2 | 1 << 9, number.to_bytes((position + 7) // 8, "little")
    else:
        flags |= 0x1FC | 3 << 9
        data = b"".join((value & (1 << 8 * size) - 1).to_bytes(size, "little") for value in values)
    tail = bytes([channel, interval]) + struct.pack("<IHB", when(since), flags, len(values)) + data
    return record(8, bytes([sum(tail) & 255]) + tail)


def heart(second):
    return 130 + second * 7 % 40


RUNNING = [*range(1, 61), *range(91, 151)]  # Seconds with samples: the run is paused from 1:00 to 1:30.
RATES = [heart(second) for second in RUNNING]
MEAN, HIGHEST, LOWEST = round(sum(RATES) / len(RATES)), max(RATES), min(RATES)


def summary(distance=36_000, timer=12_025, lift=-4):
    return event(5, 58, (0, "I", distance), (4, "I", timer), (8, "H", 2), (10, "I", 25_400), (14, "H", 334),
                 (16, "H", 300), (22, "B", MEAN), (23, "B", HIGHEST), (24, "B", LOWEST), (25, "B", 20), (26, "H", 5),
                 (28, "H", 3), (30, "h", lift), (36, "B", 176), (37, "B", 184), (39, "H", 352), (43, "B", 102),
                 (45, "H", 250))


def run(device_sport=0, start=NOW, corrected=0, closing=None, kept=1):
    """(records to the first pause, records from the resume on) of a run in the PACE 3 form: started at 0.25 s,
    paused 1:00.75 to 1:30.25, stopped at 2:30. The last four records are the stop, summary, analysis and save."""
    def part(since):
        seconds = range(since + 1, since + 61)
        return [*series(sport.HEART, 8, since + 1, 1, [heart(second) for second in seconds], start),
                *series(sport.DISTANCE, 20, since + 2, 2, [3 * second - since for second in seconds[1::2]], start),
                *series(sport.SPEED, 16, since + 2, 2, [1080] * 30, start),
                *series(sport.CADENCE, 8, since + 2, 2, [176] * 30, start),
                *series(sport.POWER, 12, since + 2, 2, [250] * 30, start),
                *series(sport.ALTITUDE, 24, since + 5, 5, [second // 5 - 25 for second in seconds[4::5]], start),
                *track(since + 1, 60, start)]
    at = lambda seconds: (0, "I", when(seconds, start))
    lap = lambda number, end, timer, distance, paused: event(
        4, 58, at(end), (4, "H", number), (6, "I", timer), (10, "I", distance), (14, "I", paused), (24, "H", 300),
        (26, "B", 150), (27, "B", 160), (31, "H", 3), (33, "H", 1), (35, "B", 176))
    head = [event(0, 30, at(0), (13, "B", device_sport), (14, "H", 250)), *part(0), event(1, 14, at(60), (5, "I", 750))]
    tail = [event(2, 14, at(90), (4, "H", 250)), *part(90),
            lap(1, 100, 7_025, 21_000, 2_950), event(6, 58, (0, "H", 1), (2, "H", 240), (4, "H", 300)),
            lap(2, 150, 5_000, 15_000, 0), event(6, 58, (0, "H", 2), (2, "H", 260), (4, "H", 320)),
            event(1, 14, at(150), (5, "I", 0)), closing or summary(),
            event(15, 58, (0, "B", 2), (5, "H", 10), (7, "H", 5), (9, "H", 2), (12, "B", 25), (13, "B", 10),
                  (0x27, "B", 55)),
            event(3, 30, at(157), (4, "H", kept), (6, "I", 36_000), (10, "I", corrected))]
    return head, tail


def sample(second, lift=-4, moving=None):
    """The sample `run` should decode to at a second."""
    late = second > 90
    paced, high = second >= (92 if late else 2), second >= (95 if late else 5)
    return [second, heart(second), second // 5 - 25 + lift if high else None, (100_000_000 + 10 * second) / 1e7,
            (200_000_000 - 5 * second) / 1e7, 3 * second - (90 if late else 0) if paced else None, 3 if paced else None,
            250 if paced else None, second != 91 if moving is None else moving, None, 176 if paced else None, None]


def several(*starts):
    return b"".join(sport_file(sum(run(start=start), []), start=start) for start in starts)


def only(test, data):
    activities = sport.decode(data)
    test.assertEqual(len(activities), 1)
    return activities[0]


def values(activity, *keys):
    return [activity[key] for key in keys]


def moved(activity, by):
    return {**activity, "offset": activity["offset"] + by, "end_offset": activity["end_offset"] + by}


class RunTests(unittest.TestCase):
    def test_run_with_pause_laps_and_summary(self):
        records = sum(run(), [])
        groups = split(records)
        activity = only(self, sport_file(records))
        self.assertGreater(len(groups), 3)  # Series and the GPS track continue across pages.
        totals = {key: value for key, value in activity.items() if key not in ("stats", "laps", "samples")}
        self.assertEqual(totals, {
            "start": NOW, "end": NOW + 150, "sport": "Outdoor Run", "device_sport": 0, "seconds": 120.25,
            "elapsed": 149.75, "distance": 360, "avg_hr": MEAN, "max_hr": HIGHEST, "kcal": 25, "ascent": 5, "descent": 3,
            "cadence": 176, "power": 250, "complete": True, "offset": 0,
            "end_offset": (len(groups) - 1) * PAGE + 16 + 23 + sum(map(len, groups[-1]))})
        self.assertEqual(activity["stats"], {
            "avg_speed": 360 / 120.25, "max_speed": 1000 / 300, "descent": 3, "min_hr": LOWEST, "avg_temp": 20,
            "strides": 176, "step_length": 1020, "max_cadence": 184, "max_power": 320, "training_load": 17,
            "aerobic_te": 2.5, "anaerobic_te": 1.0, "vo2max": 55, "elapsed": 149.75})
        self.assertEqual(activity["laps"], [
            {"start": 0.25, "seconds": 70.25, "distance": 210, "avg_hr": 150, "max_hr": 160, "speed": 210 / 70.25,
             "max_speed": 1000 / 300, "cadence": 176, "power": 240, "ascent": 3, "descent": 1},
            {"start": 100, "seconds": 50, "distance": 150, "avg_hr": 150, "max_hr": 160, "speed": 3,
             "max_speed": 1000 / 300, "cadence": 176, "power": 260, "ascent": 3, "descent": 1}])
        # One sample a second while the timer ran, none in the pause, and the first one after it marked as not moving.
        self.assertEqual(activity["samples"], [sample(second) for second in RUNNING])
        self.assertTrue(all(len(row) == 12 for row in activity["samples"]))
        json.dumps(activity)

    def test_truncated_activity_is_incomplete(self):
        head, tail = run()
        activity = only(self, sport_file(head + tail[:-4]))
        self.assertFalse(activity["complete"])
        # Without a summary the totals come from the pauses and samples, and what only a summary holds stays empty.
        self.assertEqual(values(activity, "start", "end", "seconds", "distance"), [NOW, NOW + 150, 120.25, 360])
        self.assertEqual((activity["avg_hr"], activity["max_hr"]), (sum(RATES) // len(RATES), HIGHEST))
        self.assertEqual(values(activity, "kcal", "ascent", "descent", "cadence", "power"), [None] * 5)
        self.assertEqual(len(activity["laps"]), 2)
        # The altitude correction is in the summary, so altitude waits for it; the rest of each sample is there.
        self.assertEqual(activity["samples"], [sample(second)[:2] + [None] + sample(second)[3:] for second in RUNNING])
        # A stop with no summary after it is still an activity the watch has not closed.
        self.assertFalse(only(self, sport_file(head + tail[:-3]))["complete"])
        # Cut anywhere, even inside a record, the file decodes, and is complete only once the summary is all there.
        whole = sport_file(head + tail)
        closed = whole.index(summary()) + len(summary())
        for cut in range(0, len(whole), 131):
            for activity in sport.decode(whole[:cut]):
                self.assertEqual(activity["complete"], cut >= closed)
                self.assertLessEqual(activity["end_offset"], cut)
        self.assertEqual(sport.decode(sport_file(head[:1])), [{
            "start": NOW, "end": NOW, "sport": "Outdoor Run", "device_sport": 0, "seconds": 0, "elapsed": 0,
            "distance": None, "avg_hr": None, "max_hr": None, "kcal": None, "ascent": None, "descent": None,
            "cadence": None, "power": None, "stats": {"elapsed": 0}, "samples": [], "complete": False, "laps": [],
            "offset": 0, "end_offset": 16 + 23 + 33}])

    def test_garbage_and_empty_input(self):
        noise = random.Random(7)
        for data in (b"", b"\x00", bytes(3 * PAGE), b"\xff" * 3 * PAGE, bytes(range(256)) * 40, noise.randbytes(5 * PAGE),
                     page([]), page([], start=NOW), page([noise.randbytes(3000)], start=NOW), "text", None, 5):
            self.assertEqual(sport.decode(data), [])
        # A valid file with bytes changed at random decodes to something or nothing, and never raises.
        whole = sport_file(sum(run(), []))
        for _ in range(150):
            damaged = bytearray(whole)
            for _ in range(noise.randrange(1, 12)):
                damaged[noise.randrange(len(damaged))] = noise.randrange(256)
            for activity in sport.decode(bytes(damaged)):
                self.assertIn(len(activity), (20, 21))
                self.assertTrue(all(len(row) == 12 for row in activity["samples"]))
                json.dumps(activity)

    def test_records_that_claim_more_than_they_hold(self):
        head, tail = run()
        expected = only(self, sport_file(head + tail))
        short = bytes([sport.HEART, 1]) + struct.pack("<IHB", when(5), 0x1FC | 3 << 9 | 2, 200) + bytes(8)
        inert = [record(1, bytes([sport.HEART, 0])), record(1, bytes([sport.HEART, 16, 0, 0])),  # No width; cut short.
                 record(1, bytes([0x30, 9, 1, 2])),  # Values of a channel that was never opened.
                 record(0, bytes(7)), record(0, b"\xff" * 15),  # Not a fix; a fix outside the activity.
                 record(8, bytes([0, sport.HEART, 1]) + bytes(4) + b"\xfc\x07\xff"), record(8, bytes(4)),  # Bad sums.
                 record(8, bytes([sum(short) & 255]) + short),  # 200 four-byte samples in eight bytes.
                 event(0, 4), event(1, 4), event(2, 3), event(4, 20), event(6, 6), event(15, 20, (0, "B", 2)),
                 event(3, 6), event(9, 58), event(13, 30), event(25, 14), record(5, b"dev:SYNTHETIC V 0"),
                 record(7, bytes(3))]
        mixed = [item for pair in zip(head + tail, itertools.cycle(inert)) for item in pair]
        activity = only(self, sport_file([record(0, b"\x7f\xff\xff")] + mixed))  # First, a GPS step with no fix.
        self.assertEqual({**activity, "end_offset": 0}, {**expected, "end_offset": 0})
        # A count that does not match its record: the channel's later values have no known place until it is reopened.
        liar = record(1, bytes([sport.HEART, 127 << 1 | 1, 1, 2, 3]))
        rates = [row[1] for row in only(self, sport_file(head[:3] + [liar] + head[3:] + tail))["samples"]]
        self.assertEqual(rates, [heart(second) if second <= 40 or second > 90 else None for second in RUNNING])
        # A summary too short to hold its values is not read at all.
        stub = event(5, 20, (0, "I", 36_000), (4, "I", 12_025))
        activity = only(self, sport_file(head + tail[:-3] + [stub] + tail[-2:]))
        self.assertEqual(values(activity, "complete", "kcal", "seconds", "distance"), [True, None, 120.25, 360])

    def test_repeated_page_counts_once(self):
        groups = split(sum(run(), []))
        pages = [page(group, 7 + i, NOW, 0, i) for i, group in enumerate(groups)]
        expected = only(self, b"".join(pages))
        for again in range(len(pages)):
            activity = only(self, b"".join(pages[:again + 1] + pages[again:]))
            self.assertEqual({**activity, "end_offset": 0}, {**expected, "end_offset": 0})
        self.assertEqual(only(self, b"".join(pages + pages)), expected)
        # A page read while the watch was still filling it, then again once full: the fuller copy stands.
        for again, group in enumerate(groups):
            early = page(group[:len(group) // 2], 7 + again, NOW, 0, again)
            activity = only(self, b"".join(pages[:again] + [early] + pages[again:]))
            self.assertEqual({**activity, "end_offset": 0}, {**expected, "end_offset": 0})

    def test_missing_page_misplaces_nothing(self):
        pages = [page(group, 7 + i, NOW, 0, i) for i, group in enumerate(split(sum(run(), [])))]
        whole = {row[0]: row for row in only(self, b"".join(pages))["samples"]}
        for gone in range(1, len(pages)):
            found = sport.decode(b"".join(pages[:gone] + pages[gone + 1:]))
            rows = [row for activity in found for row in activity["samples"]]
            self.assertTrue(rows)
            for row in rows:
                for column in (1, 3, 4, 5):  # Heart rate, position and distance all change with time here.
                    self.assertIn(row[column], (None, whole[row[0]][column]))

    def test_file_that_begins_mid_activity(self):
        head, tail = run()
        self.assertNotIn("partial", only(self, sport_file(head + tail)))
        # With or without a repeat of the start record, an activity whose first page is missing says so.
        for records in (head[:1] + tail, tail):
            activity = only(self, sport_file(records, index=4))
            self.assertIs(activity["partial"], True)
            self.assertEqual(values(activity, "start", "complete", "seconds", "distance"), [NOW, True, 120.25, 360])
            self.assertEqual(activity["samples"], [sample(second, moving=True) for second in range(91, 151)])
        # A first page whose start record is nowhere in the file is not believed.
        self.assertEqual(sport.decode(sport_file(tail, room=PAGE - 100)), [])

    def test_reading_on_from_a_page_inside_an_activity(self):
        data = several(NOW, NOW + 1000, NOW + 2000)
        whole = sport.decode(data)
        self.assertEqual([activity["start"] for activity in whole], [NOW, NOW + 1000, NOW + 2000])
        self.assertFalse(any("partial" in activity for activity in whole))
        for pages in range(1, whole[1]["offset"] // PAGE):
            first, *rest = sport.decode(data[pages * PAGE:])
            self.assertIs(first["partial"], True)
            self.assertEqual((first["start"], first["offset"]), (NOW, 0))
            self.assertEqual(rest, [moved(activity, -pages * PAGE) for activity in whole[1:]])
        # From an activity's own offset it is whole again.
        at = whole[1]["offset"]
        self.assertEqual(sport.decode(data[at:]), [moved(activity, -at) for activity in whole[1:]])


class FormatTests(unittest.TestCase):
    def test_delta_packed_series(self):
        seconds = range(1, 31)
        climb = [60 - second if second < 20 else 21 + second for second in seconds]
        records = [event(0, 16, (0, "I", when(0)), (13, "B", 14)),
                   packed(sport.HEART, 1, 1, [heart(second) for second in seconds]),
                   packed(sport.DISTANCE, 1, 1, [3 * second for second in seconds], size=4, width=5),
                   packed(sport.ALTITUDE, 1, 1, climb, size=2, width=4),
                   packed(sport.SPEED, 2, 2, [1080] * 15, size=2), packed(sport.CADENCE, 2, 2, [170] * 15),
                   packed(sport.TEMPERATURE, 1, 10, [0xF6] * 3),
                   packed(sport.POSITION, 1, 1, [-200_000_000 - 5 * second for second in seconds], size=4),
                   packed(sport.POSITION, 1, 1, [100_000_000 + 10 * second for second in seconds], size=4, group=1),
                   packed(sport.DYNAMICS, 1, 1, [250, 0, 251] * 10, size=2, group=1),
                   packed(sport.DYNAMICS, 1, 1, [90] * 30, size=2, group=3),
                   packed(sport.DYNAMICS, 1, 1, [75] * 30, size=2, group=4),
                   packed(sport.DYNAMICS, 1, 1, [498] * 30, size=2, group=2),  # A pod at the waist: 49.8% left.
                   event(1, 14, (0, "I", when(30))), summary(9_000, 3_000, lift=6)]
        activity = only(self, sport_file(records, start=None))
        self.assertEqual(values(activity, "sport", "seconds", "elapsed", "distance"), ["Track Run", 30, 30, 90])
        self.assertEqual(activity["offset"], 16)
        self.assertNotIn("partial", activity)
        dynamics = values(activity["stats"], "ground_contact", "vertical_oscillation", "vertical_ratio", "balance")
        self.assertEqual(dynamics, [250, 90, 7.5, 49.8])
        self.assertEqual(activity["samples"], [
            [second, heart(second), climb[second - 1] + 6, (100_000_000 + 10 * second) / 1e7,
             (-200_000_000 - 5 * second) / 1e7, 3 * second, 3 if second > 1 else None, None, True, None,
             170 if second > 1 else None, -10 if second < 22 else None,
             (250, None, 251)[(second - 1) % 3], 90, 7.5, 49.8] for second in seconds])  # No reading is written as 0.
        # The same records after a repeat of one of their pages.
        pages = [page(group, 7 + i) for i, group in enumerate(split(records, 300))]
        self.assertEqual(only(self, b"".join(pages[:2] + pages[1:]))["samples"], activity["samples"])

    def test_packed_altitude_below_zero(self):
        # Before the summary's correction the watch often sits a few metres under zero, stored unsigned.
        seconds = range(1, 31)
        records = [event(0, 16, (0, "I", when(0)), (13, "B", 14)),
                   packed(sport.HEART, 1, 1, [heart(second) for second in seconds]),
                   packed(sport.ALTITUDE, 1, 1, [second - 12 for second in seconds], size=4),
                   event(1, 14, (0, "I", when(30))), summary(9_000, 3_000, lift=6)]
        activity = only(self, sport_file(records, start=None))
        self.assertEqual([row[2] for row in activity["samples"]], [second - 6 for second in seconds])

    def test_unpack(self):
        self.assertEqual(sport.unpack(packed(0, 0, 1, [7, 9, 4, 4, 300], size=2, width=10)[9:]), [7, 9, 4, 4, 300])
        self.assertEqual(sport.unpack(packed(0, 0, 1, [0, 65_535, 1], size=2)[9:]), [0, 65_535, 1])
        self.assertEqual(sport.unpack(struct.pack("<HB", 3 << 9 | 7 << 2, 3) + b"\x05\x06\x07"), [5, 6, 7])  # 8 bits each.
        self.assertEqual(sport.unpack(struct.pack("<HB", 1 << 9 | 3 << 2, 0)), [])
        self.assertEqual(sport.unpack(struct.pack("<HB", 1 << 9 | 3 << 2, 4)), [0, 0, 0, 0])  # Past the end reads as 0.
        for damaged in (b"", b"\x00\x00", struct.pack("<HB", 3 << 9 | 0x1FC | 2, 9) + bytes(8)):
            self.assertRaises(ValueError, sport.unpack, damaged)

    def test_indoor_run_takes_the_corrected_distance(self):
        head, tail = run(device_sport=1, corrected=40_000)
        activity = only(self, sport_file(head + tail, device_sport=1))
        self.assertEqual((activity["sport"], activity["seconds"]), ("Indoor Run", 120.25))
        for value in (activity["distance"], activity["samples"][-1][5], sum(lap["distance"] for lap in activity["laps"])):
            self.assertAlmostEqual(value, 400)
        self.assertAlmostEqual(activity["samples"][-1][6], 3 * 400 / 360)
        # Outdoors that field of the save record means something else.
        self.assertEqual(only(self, sport_file(sum(run(corrected=40_000), [])))["distance"], 360)

    def test_sports_without_a_known_summary(self):
        # A summary that agrees with the pauses and the heart-rate samples is read for its totals alone.
        activity = only(self, sport_file(sum(run(device_sport=4), []), device_sport=4))
        self.assertEqual(values(activity, "sport", "device_sport", "complete"), ["Bike", 4, True])
        self.assertEqual(values(activity, "seconds", "distance", "kcal"), [120.25, 360, 25])
        self.assertEqual(values(activity, "avg_hr", "max_hr"), [MEAN, HIGHEST])
        self.assertEqual(values(activity, "ascent", "descent", "cadence", "power"), [None] * 4)
        self.assertEqual(activity["stats"], {"avg_speed": 360 / 120.25, "training_load": 17, "aerobic_te": 2.5,
                                             "anaerobic_te": 1.0, "vo2max": 55, "elapsed": 149.75})
        self.assertEqual([lap["seconds"] for lap in activity["laps"]], [70.25, 50])
        self.assertEqual(activity["samples"], [sample(second, lift=0)[:10] + [None, None] for second in RUNNING])
        # One that does not is left unread: time from the pauses, the rest from the samples, and no calories.
        strange = event(5, 58, (2, "I", 99_999), (9, "I", 12_025), (20, "I", 25_400), (40, "B", MEAN), (41, "B", HIGHEST))
        activity = only(self, sport_file(sum(run(device_sport=200, closing=strange), []), device_sport=200))
        self.assertEqual(values(activity, "sport", "device_sport", "complete"), ["Workout", 200, True])
        self.assertEqual(values(activity, "seconds", "distance", "avg_hr", "max_hr", "kcal"),
                         [120.25, 360, sum(RATES) // len(RATES), HIGHEST, None])
        self.assertEqual((activity["laps"], len(activity["samples"])), ([], len(RUNNING)))
        # A sport taken to keep a run's summary gets a run's totals when the summary fits, and is left unread when not.
        activity = only(self, sport_file(sum(run(device_sport=5), []), device_sport=5))
        self.assertEqual(values(activity, "sport", "seconds", "kcal", "ascent"), ["Trail Run", 120.25, 25, 5])
        self.assertEqual(activity["samples"], [sample(second) for second in RUNNING])
        activity = only(self, sport_file(sum(run(device_sport=5, closing=strange), []), device_sport=5))
        self.assertEqual(values(activity, "sport", "seconds", "kcal", "ascent"), ["Trail Run", 120.25, None, None])
        self.assertEqual(len(activity["laps"]), 2)

    def test_a_custom_sport_keeps_its_totals_in_a_message(self):
        def varint(value):
            out = b""
            while value > 127:
                out, value = out + bytes([value & 127 | 128]), value >> 7
            return out + bytes([value])
        number = lambda field, value: varint(field << 3) + varint(value)
        inner = b"".join(number(*pair) for pair in ((11, 120_250), (16, 36_000), (25, 25_400), (26, MEAN), (27, HIGHEST),
                                                    (28, LOWEST)))
        message = number(1, 4) + varint(2 << 3 | 2) + varint(len(inner)) + inner
        totals = record(4, bytes([20]) + struct.pack("<H", len(message)) + message)
        activity = only(self, sport_file(sum(run(device_sport=29, closing=totals), []), device_sport=29))
        self.assertEqual(values(activity, "sport", "complete", "seconds", "distance", "kcal"), ["Workout", True, 120.25, 360, 25])
        self.assertEqual(values(activity, "avg_hr", "max_hr"), [MEAN, HIGHEST])
        self.assertEqual(activity["stats"]["min_hr"], LOWEST)
        # One that disagrees with the pauses is not believed, and a cut-off one is read as far as it goes.
        inner = number(11, 999_000) + inner[len(number(11, 120_250)):]
        message = number(1, 4) + varint(2 << 3 | 2) + varint(len(inner)) + inner
        for closing in (record(4, bytes([20]) + struct.pack("<H", len(message)) + message),
                        record(4, bytes([20]) + struct.pack("<H", 200) + message[:9])):
            activity = only(self, sport_file(sum(run(device_sport=29, closing=closing), []), device_sport=29))
            self.assertEqual(values(activity, "complete", "seconds", "kcal"), [True, 120.25, None])

    def test_one_discarded_on_the_watch_is_left_out(self):
        for flag in (0, 254):
            self.assertEqual(sport.decode(sport_file(sum(run(kept=flag), []))), [])
        kept, thrown = run(), run(start=NOW + 1000, kept=254)
        data = sport_file(sum(kept, [])) + sport_file(sum(thrown, []), start=NOW + 1000)
        self.assertEqual([activity["start"] for activity in sport.decode(data)], [NOW])

    def test_names_follow_the_ones_coros_shows(self):
        for code, name in ((9, "Gym Cardio"), (41, "Basketball"), (43, "Pickleball"), (2, "Open Water Swim")):
            self.assertEqual(sport.NAMES[sport._sport(code)], name)

    def test_snowboard_and_jump_rope_summaries(self):
        snow = event(5, 58, (0, "I", 36_000), (4, "I", 12_025), (8, "I", 6_000), (12, "H", 2), (14, "I", 25_400),
                     (20, "H", 3_600), (26, "B", 100), (27, "B", 120), (28, "B", 80), (32, "H", 150))
        activity = only(self, sport_file(sum(run(device_sport=11, closing=snow), []), device_sport=11))
        self.assertEqual(values(activity, "sport", "seconds", "distance", "kcal"), ["Snowboard", 120.25, 360, 25])
        self.assertEqual(values(activity, "avg_hr", "max_hr", "descent", "ascent", "laps"), [100, 120, 150, None, []])
        self.assertEqual([activity["stats"][key] for key in ("avg_speed", "max_speed", "runs")], [6, 10, 2])
        rope = event(5, 58, (2, "I", 12_025), (8, "I", 25_400), (14, "B", 110), (15, "B", 140), (16, "B", 70),
                     (26, "H", 500), (30, "H", 40), (34, "H", 60))
        activity = only(self, sport_file(sum(run(device_sport=28, closing=rope), []), device_sport=28))
        self.assertEqual(values(activity, "sport", "seconds", "distance", "kcal"), ["Jump Rope", 120.25, None, 25])
        self.assertEqual((activity["avg_hr"], activity["max_hr"], activity["stats"]["jumps"]), (110, 140, 500))


class FileTests(unittest.TestCase):
    def test_activities_come_oldest_first(self):
        first, second = sport.decode(several(NOW, NOW + 1000))
        self.assertEqual((first["start"], second["start"]), (NOW, NOW + 1000))
        self.assertEqual((first["samples"], first["laps"]), (second["samples"], second["laps"]))
        self.assertEqual(second["offset"] % PAGE, 0)
        self.assertLessEqual(first["end_offset"], second["offset"])

    def test_one_starting_inside_another_is_dropped(self):
        self.assertEqual([activity["start"] for activity in sport.decode(several(NOW, NOW + 100))], [NOW])

    def test_stop_a_week_out_is_dropped(self):
        head, tail = run()
        late = event(1, 14, (0, "I", when(8 * 86_400)), (5, "I", 0))
        data = sport_file(head + tail[:-4] + [late] + tail[-3:]) + several(NOW + 1000)
        self.assertEqual([activity["start"] for activity in sport.decode(data)], [NOW + 1000])

    def test_limits(self):
        head, tail = run()
        laps = [event(4, 58, (0, "I", when(150)), (4, "H", number), (6, "I", 10)) for number in range(3, 3000)]
        activity = only(self, sport_file(head + tail[:-4] + laps + tail[-4:], room=3000))
        self.assertEqual(len(activity["laps"]), sport.MAX_LAPS)
        with mock.patch.object(sport, "MAX_SAMPLES", 50):
            self.assertEqual(len(only(self, sport_file(head + tail))["samples"]), 50)
        with mock.patch.object(sport, "MAX_FILE_SECONDS", 200):  # Newest first, until the file's time budget is spent.
            self.assertEqual([activity["start"] for activity in sport.decode(several(NOW, NOW + 1000))], [NOW + 1000])


if __name__ == "__main__":
    unittest.main()
