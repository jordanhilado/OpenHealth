"""COROS watch protocol, sign-in and the read-only probe, against a simulated watch."""

import asyncio
import base64
import binascii
import contextlib
import io
import json
import struct
import tempfile
import unittest
from pathlib import Path

from cryptography.hazmat.primitives import hashes, padding
from cryptography.hazmat.primitives.asymmetric import padding as rsa_padding, rsa
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat

from openhealth.corosble import account, probe, protocol, sync
from openhealth.corosble.account import AccountError, WatchAuth
from openhealth.corosble.protocol import ProtocolError
from openhealth.corosble.session import Session

# Shared with CorosLink's own TypeScript, Python and Swift tests (coros-sync-file-vectors.json).
REQUESTS = [
    (14, 0, 0, 1792300000, 25200, "0e000000000060f910181c030000000000000000",
     ["7c010e000000000060f910181c03000000000000", "7c000000ae"]),
    (14, 8192, 3, 1792300000, -18000, "0e002000000060f91018ec030000000003000000",
     ["7c010e002000000060f91018ec03000000000300", "7c000000a1"]),
    (14, 1, 0, 1792300123, -12600, "0e0100000000dbf91018f2030000000000000000",
     ["7c010e0100000000dbf91018f203000000000000", "7c00000000"]),
]
BLOCK_HEADER = ["7c010000000032009600000046ad0014020e0300", "7c0000e2"]
BLOCK_BULK = ["7c000e0b30557a9fc4e90e33587da2c7ec11365b", "7c010e80a5caef14395e83a8cdf2173c6186abd0",
              "7c000ef51a3f6489aed3f81d42678cb1d6fb20"]
BLOCK_PAYLOAD = "960000000b30557a9fc4e90e33587da2c7ec11365b80a5caef14395e83a8cdf2173c6186abd0f51a3f6489aed3f81d42678cb1d6fb20"

USER = 4611686018427387999  # Larger than a double holds exactly.
NOW = 1_797_000_000


def record(kind, body, unit=1):
    """One record as the watch writes it; `unit` is the page's length unit."""
    length = len(body) // unit
    if kind < 8 and length < 16:
        return bytes([(kind << 1) | (length << 4)]) + body
    value = 1 | ((kind & 7) << 1) | ((length & 0xF) << 4) | ((kind >> 3) << 8) | ((length >> 4) << 10)
    return struct.pack("<H", value) + body


def page(records, number=1, file_type=1):
    """A page as a Pace 3 writes it: a 14-byte marker carrying the page's running number, then records."""
    marker = b"\xa5\x5a\x00" + bytes([file_type, 1]) + struct.pack("<I", number) + b"\x04\x02\x09\x00\x00"
    data = bytes.fromhex("ef03") + marker + b"".join(records)
    return data + bytes(protocol.PAGE - len(data))


def daily_file(pages=3):
    minute = (NOW - protocol.MOBILE_EPOCH) // 60
    out = b""
    for number in range(pages):
        rows = [record(0, struct.pack("<Ib", NOW - protocol.MOBILE_EPOCH, -28))]
        rows += [record(1, (minute - number * 60 - i).to_bytes(3, "little") + bytes([52 + i % 9, 0x10])) for i in range(40)]
        rows += [record(4, struct.pack("<IB", NOW - protocol.MOBILE_EPOCH - 3600, 0xFA)), record(8, bytes([4]) + bytes(20))]
        out += page(rows, number + 1)
    return out


def sport_file(pages=1, blank=0):
    """`pages` written pages numbered in a row, one activity start on each, then unwritten space."""
    return b"".join(
        page([record(4, bytes([0]) + struct.pack("<I", NOW - protocol.MOBILE_EPOCH - 7200 * (pages - n)) + bytes(16)),
              record(8, bytes(12))], 1069 + n, 5) for n in range(pages)) + b"\xff" * (protocol.PAGE * blank)


class FakeWatch:
    """A link that answers like a watch: sign-in challenge, step totals and file blocks."""

    max_write = 180

    def __init__(self, public_key, files, block=4096, status=5, flags=5, key_id=0):
        self.public_key = public_key
        self.files = files
        self.block = block
        self.challenge = bytes([status]) + bytes(6) + struct.pack("<H", key_id) + bytes([flags, 0]) + b"\x11\x22\x33\x44" + bytes(2)
        self.replies = {}
        self.pending = []
        self.acknowledged = False
        self.lose = []  # [file, offset, packet] to drop once each
        self.requests = []
        self.challenges = 0
        self.callback = None
        self.signed = False

    def listen(self, callback):
        self.callback = callback

    def send(self, opcode, payload):
        for frame in protocol.frames(opcode, payload, 20):
            self.callback("control", frame)

    async def write(self, channel, data):
        if data[0] == 0x7D:
            self.acknowledged = True
        if channel == "bulk":
            for packet in self.pending[:2]:
                self.callback("bulk", packet)
            self.pending = self.pending[2:]
            return
        payload = self.replies.setdefault(data[0], protocol.Reply(data[0])).accept(data)
        if payload is None:
            return
        if data[0] == protocol.BIND and len(payload) == 17:
            self.challenges += 1
            self.challenge = self.challenge[:11] + bytes([self.challenges] * 4) + self.challenge[15:]
            self.send(protocol.BIND, self.challenge)
        elif data[0] == protocol.BIND:
            base, signature, user, nonce = payload[:17], payload[25:281], payload[281:289], payload[289:293]
            try:
                self.public_key.verify(signature, nonce + user, rsa_padding.PKCS1v15(), hashes.SHA256())
                ok = nonce == self.challenge[11:15] and base[16] == 0x80
            except Exception:
                ok = False
            self.signed = ok
            self.send(protocol.BIND, bytes([1 if ok else 5]) + bytes(9) + bytes([0 if ok else 4]) + bytes(6))
        elif data[0] == protocol.PEDOMETER:
            self.send(protocol.PEDOMETER, struct.pack("<iiiiBBH", 8040, 612_300, 412_000, 3600, 12, 23, 0))
        elif data[0] == protocol.SYNC:
            index, offset = payload[0], int.from_bytes(payload[1:5], "little")
            content = self.files.get(index, b"")
            chunk = content[offset:offset + self.block]
            crc = binascii.crc_hqx(chunk, 0xFFFF)
            self.requests.append((index, offset))
            self.pending = [bytes([protocol.SYNC, i % 2, index]) + chunk[o:o + 17] for i, o in enumerate(range(0, len(chunk), 17))]
            for lost in [row for row in self.lose if row[:2] == [index, offset]][:1]:
                self.lose.remove(lost)
                del self.pending[lost[2]]
            self.send(protocol.SYNC, bytes(4) + struct.pack("<HIH", len(chunk), len(content) - offset, crc)
                      + bytes([0, 20, 2, index, 3, 0, 0]))


class Protocol(unittest.TestCase):
    def test_requests_match_shared_vectors(self):
        for index, offset, selector, now, zone, payload, frames in REQUESTS:
            built = protocol.sync_request(index, offset, selector, now, zone)
            self.assertEqual(built.hex(), payload)
            self.assertEqual([f.hex() for f in protocol.frames(protocol.SYNC, built, 20)], frames)

    def test_block_matches_shared_vector(self):
        receiver = protocol.BlockReceiver(14, 0, now=NOW, utc_offset=0)
        self.assertIsNone(receiver.accept(bytes.fromhex(BLOCK_HEADER[0]), True))
        self.assertEqual(receiver.accept(bytes.fromhex(BLOCK_HEADER[1]), True), ("window", bytes.fromhex("7c000e")))
        self.assertIsNone(receiver.accept(bytes.fromhex(BLOCK_BULK[0]), False))
        self.assertEqual(receiver.accept(bytes.fromhex(BLOCK_BULK[1]), False), ("window", bytes.fromhex("7c000e")))
        step = receiver.accept(bytes.fromhex(BLOCK_BULK[2]), False)
        self.assertEqual(struct.pack("<I", receiver.remaining) + step[1], bytes.fromhex(BLOCK_PAYLOAD))

    def test_damaged_block_and_write_files_are_refused(self):
        receiver = protocol.BlockReceiver(14, 0, now=NOW, utc_offset=0)
        for frame in BLOCK_HEADER:
            receiver.accept(bytes.fromhex(frame), True)
        damaged = bytearray.fromhex(BLOCK_BULK[2])
        damaged[5] ^= 1
        receiver.accept(bytes.fromhex(BLOCK_BULK[0]), False)
        receiver.accept(bytes.fromhex(BLOCK_BULK[1]), False)
        with self.assertRaises(ProtocolError):
            receiver.accept(bytes(damaged), False)
        for index in (8, 41, 42, 80, 93):
            with self.assertRaises(ProtocolError):
                protocol.sync_request(index, 0)

    def test_reply_checksum_and_sequence(self):
        frames = protocol.frames(0x90, bytes(range(40)), 20)
        reply = protocol.Reply(0x90)
        self.assertEqual([reply.accept(f) for f in frames][-1], bytes(range(40)))
        with self.assertRaises(ProtocolError):
            protocol.Reply(0x90).accept(frames[-1][:-1] + b"\0")
        out_of_order = protocol.Reply(0x90)
        out_of_order.accept(frames[0])
        with self.assertRaises(ProtocolError):
            out_of_order.accept(frames[0])

    def test_record_walk(self):
        records, markers = protocol.walk_records(daily_file(2))
        self.assertEqual(markers, 2)
        kinds = [kind for _, kind, _ in records]
        self.assertEqual((kinds.count(1), kinds.count(4), kinds.count(8), kinds.count(0x1F)), (80, 2, 2, 2))
        self.assertEqual(protocol.walk_records(bytes(5000)), ([], 0))
        self.assertEqual(protocol.pedometer(struct.pack("<iiiiBBH", 8040, 612_300, 412_000, 3600, 12, 23, 0)),
                         {"steps": 8040, "distance_m": 6123.0, "kcal": 412, "active_seconds": 3600, "month": 12, "day": 23})


PRIVATE = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class Keys:
    private = PRIVATE
    other = OTHER

    def reply(self, private=None, public=None, user=USER):
        private = private or self.private
        public = (public or private).public_key()
        secret = b"0123456789abcdef"
        info = json.dumps({"userId": USER, "createTime": 1_700_000_000,
                           "privateKey": base64.encodebytes(private.private_bytes(
                               Encoding.DER, PrivateFormat.TraditionalOpenSSL, NoEncryption())).decode(),
                           "publicKey": base64.b64encode(public.public_bytes(
                               Encoding.DER, PublicFormat.SubjectPublicKeyInfo)).decode()}).encode()
        padder = padding.PKCS7(128).padder()
        enc = account._aes(secret).encryptor()
        sealed = enc.update(padder.update(bytes(b ^ secret[i % 16] for i, b in enumerate(info))) + padder.finalize()) + enc.finalize()
        return {"userId": user, "appEncKey": secret.decode(), "userKey": base64.b64encode(sealed).decode(), "unit": 1,
                "userProfile": {"dataCollectSwitch": 3}, "accessToken": "not-kept"}

    def key(self):
        return account.decode_key(self.reply())


class Account(Keys, unittest.TestCase):
    def test_key_envelope(self):
        key = self.key()
        self.assertEqual((key["user"], key["unit"], key["switch"], key["issued"]), (str(USER), 1, 3, 1_700_000_000))
        self.assertNotIn("accessToken", key)
        for bad in (self.reply(public=self.other), self.reply(user=USER + 1), {**self.reply(), "unit": 2},
                    {**self.reply(), "userKey": "AAAA"}, {}):
            with self.assertRaises(AccountError) as caught:
                account.decode_key(bad)
            self.assertNotIn("MII", str(caught.exception))

    def test_login_retries_session_conflict_and_hides_password(self):
        calls = []

        class Response:
            status_code = 200

            def __init__(self, body):
                self.body = body

            def json(self):
                return self.body

        def post(url, json, headers, timeout):
            calls.append((url, json, headers))
            return Response({"result": "1115"} if json["checkStatus"] else {"result": "0000", "data": self.reply()})

        data = account.login("runner@example.com", "hunter2", "eu", "ab" * 16, post=post)
        self.assertEqual(data["unit"], 1)
        self.assertEqual([c[1]["checkStatus"] for c in calls], [1, 0])
        self.assertTrue(calls[0][0].startswith("https://apieu.coros.com/coros/user/login"))
        sent = json.dumps(calls[0][1])
        self.assertNotIn("hunter2", sent)
        self.assertNotIn("runner@example.com", sent)
        self.assertIn('"userId":0,', calls[0][2]["YFHeader"])
        with self.assertRaises(AccountError) as caught:
            account.login("a@example.com", "x", "us", "ab" * 16,
                          post=lambda *a, **k: Response({"result": "1030", "message": "Wrong password"}))
        self.assertIn("1030", str(caught.exception))

    def test_challenge_is_signed_only_when_recognised(self):
        auth = WatchAuth(self.key(), now=NOW)
        self.assertEqual((auth.base[0], auth.base[16], len(auth.base)), (1, 0x80, 17))
        self.assertEqual(auth.base[1:5], struct.pack("<I", account.crc32_mpeg2(USER.to_bytes(8, "little"))))

        def challenge(status=5, flags=5, key_id=0):
            return bytes([status]) + bytes(6) + struct.pack("<H", key_id) + bytes([flags, 0]) + b"\x01\x02\x03\x04" + bytes(2)
        signed = auth.signed(challenge())
        self.assertEqual(len(signed), 17 + 8 + 256 + 8 + 4)
        self.private.public_key().verify(signed[25:281], b"\x01\x02\x03\x04" + USER.to_bytes(8, "little"),
                                         rsa_padding.PKCS1v15(), hashes.SHA256())
        self.assertEqual(auth.signed(challenge(key_id=auth.key_id))[:17], auth.base)
        for refused in (challenge(status=2), challenge(flags=4), challenge(flags=7), challenge(status=1),
                        challenge(key_id=auth.key_id ^ 1), bytes(16)):
            with self.assertRaises(AccountError):
                auth.signed(refused)
        auth.check(bytes([1]) + bytes(16))
        with self.assertRaises(AccountError) as caught:
            auth.check(bytes([5]) + bytes(9) + bytes([4]) + bytes(6))
        self.assertIn("cleared its own", str(caught.exception))


class Probe(Keys, unittest.TestCase):
    def run_probe(self, watch, confirm=lambda: True, full=False, recent=0):
        sync.SETTLE = 0
        capture, report = [], {}
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()) as printed:
            async def go():
                return await probe.examine(Session(watch, capture), WatchAuth(self.key(), now=NOW), Path(folder),
                                           confirm, report, full, "test", recent)
            passed = asyncio.run(go())
            saved = {p.name: p.read_bytes() for p in Path(folder).iterdir()}
        return passed, report, capture, saved, printed.getvalue()

    def test_first_blocks(self):
        watch = FakeWatch(self.private.public_key(), {5: daily_file(), 14: sport_file()})
        passed, report, capture, saved, printed = self.run_probe(watch)
        self.assertTrue(passed and watch.signed)
        self.assertFalse(watch.acknowledged)
        self.assertEqual(report["today"]["steps"], 8040)
        daily, sport = report["files"]
        self.assertEqual((daily["total_bytes"], daily["read_bytes"], daily["heart_rate_minutes"]), (12_288, 4096, 40))
        self.assertEqual((sport["activity_starts"], sport["series_records"]), (1, 1))
        self.assertEqual(saved["file5-test.bin"], daily_file()[:4096])
        # The sign-in exchange is never captured, and no key material reaches the report or the screen.
        self.assertFalse([row for row in capture if row["x"].startswith("a5")])
        self.assertTrue([row for row in capture if row["c"] == "bulk"])
        self.assertNotIn("private", json.dumps(report) + printed)

    def test_full_read_spans_blocks(self):
        watch = FakeWatch(self.private.public_key(), {5: daily_file(), 14: sport_file()})
        passed, report, _, saved, _ = self.run_probe(watch, full=True)
        self.assertTrue(passed)
        self.assertEqual(saved["file5-test.bin"], daily_file())
        self.assertEqual(report["files"][0]["heart_rate_minutes"], 120)

    def test_lost_packet_is_asked_for_again(self):
        watch = FakeWatch(self.private.public_key(), {5: daily_file(), 14: sport_file()})
        watch.lose = [[5, 4096, 0], [5, 8192, 7]]
        passed, report, _, saved, _ = self.run_probe(watch, full=True)
        self.assertTrue(passed)
        self.assertEqual(saved["file5-test.bin"], daily_file())
        self.assertEqual(watch.requests.count((5, 4096)), 2)
        self.assertNotIn("error", report["files"][0])

    def test_a_read_that_keeps_failing_leaves_what_it_got(self):
        watch = FakeWatch(self.private.public_key(), {5: daily_file(), 14: sport_file()})
        watch.lose = [[5, 8192, 0]] * sync.RETRIES
        passed, report, _, saved, printed = self.run_probe(watch, full=True)
        self.assertFalse(passed)
        self.assertEqual(saved["file5-test.bin"], daily_file()[:8192])
        self.assertEqual((report["files"][0]["to_byte"], report["checks"]["file_5"]), (8192, False))
        self.assertIn("error", report["files"][0])
        self.assertIn("file14-test.bin", saved)  # The other file is still read.

    def test_recent_reads_only_the_newest_written_activities(self):
        whole = sport_file(pages=37, blank=91)
        watch = FakeWatch(self.private.public_key(), {5: daily_file(), 14: whole})
        passed, report, _, saved, _ = self.run_probe(watch, recent=5 * 4096)
        self.assertTrue(passed)
        self.assertEqual(saved["file5-test.bin"], daily_file())  # The daily file is small and read whole.
        self.assertEqual(saved["file14-test.bin"], whole[32 * 4096:37 * 4096])
        sport = report["files"][1]
        self.assertEqual((sport["from_byte"], sport["to_byte"], sport["activity_starts"]), (32 * 4096, 37 * 4096, 5))
        self.assertLess(len([r for r in watch.requests if r[0] == 14]), 20)
        # A store written to its very end, and one holding less than the amount asked for.
        for whole, begin, end in ((sport_file(pages=16), 11, 16), (sport_file(pages=3, blank=2), 0, 3)):
            watch = FakeWatch(self.private.public_key(), {5: daily_file(), 14: whole})
            _, report, _, saved, _ = self.run_probe(watch, recent=5 * 4096)
            self.assertEqual(saved["file14-test.bin"], whole[begin * 4096:end * 4096])

    def test_empty_activity_file_does_not_fail_the_probe(self):
        passed, report, _, saved, _ = self.run_probe(FakeWatch(self.private.public_key(), {5: daily_file()}))
        self.assertTrue(passed)
        self.assertIn("error", report["files"][1])
        self.assertNotIn("file14-test.bin", saved)

    def test_nothing_is_signed_without_consent_or_for_another_account(self):
        watch = FakeWatch(self.private.public_key(), {5: daily_file()})
        passed, report, _, saved, _ = self.run_probe(watch, confirm=lambda: False)
        self.assertFalse(passed or watch.signed or saved)
        self.assertNotIn("bind", report)
        # After the pause for consent, the challenge that is answered is a fresh one.
        asked = []
        passed, _, _, _, _ = self.run_probe(watch, confirm=lambda: asked.append(1) or True)
        self.assertTrue(passed and watch.signed and asked)
        self.assertEqual(watch.challenges, 3)

    def test_a_watch_that_confirms_the_key_is_signed_in_without_a_pause(self):
        key_id = WatchAuth(self.key(), now=NOW).key_id
        watch = FakeWatch(self.private.public_key(), {5: daily_file()}, key_id=key_id)
        passed, _, _, _, _ = self.run_probe(watch, confirm=lambda: self.fail("asked"))
        self.assertTrue(passed and watch.signed)
        self.assertEqual(watch.challenges, 1)
        stranger = FakeWatch(self.private.public_key(), {5: daily_file()}, key_id=key_id ^ 1)
        with self.assertRaises(AccountError):
            self.run_probe(stranger)
        self.assertFalse(stranger.signed)
        other = FakeWatch(self.private.public_key(), {5: daily_file()}, status=2)
        with self.assertRaises(AccountError):
            self.run_probe(other)
        self.assertFalse(other.signed)

    def test_wrong_key_is_reported(self):
        watch = FakeWatch(self.other.public_key(), {5: daily_file()})
        with self.assertRaises(AccountError) as caught:
            self.run_probe(watch)
        self.assertIn("cleared its own", str(caught.exception))


class Names(unittest.TestCase):
    def test_only_watches_are_offered(self):
        from openhealth.corosble.session import is_watch
        self.assertTrue(is_watch("COROS PACE 3 A1B2C3"))
        self.assertTrue(is_watch("COROS APEX 2 Pro 00FF00"))
        for other in ("COROS HEART RATE A1B2C3", "COROS POD 2 A1B2C3", "COROS DURA A1B2C3", "Another watch", "", None):
            self.assertFalse(is_watch(other), other)


if __name__ == "__main__":
    unittest.main()
