"""The COROS account key a watch checks, and the watch sign-in (SystemBind) it is used for.

A watch only talks to a client that signs its challenge with the account's RSA key.
COROS returns that key from a mobile-app sign-in; the password is used for that one
request and never stored. Error messages here never quote keys, tokens or replies.
"""

import base64
import hashlib
import json
import os
import struct
import time
from datetime import datetime

import requests
from cryptography.hazmat.primitives import hashes, padding
from cryptography.hazmat.primitives.asymmetric import padding as rsa_padding, rsa
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.serialization import (Encoding, PrivateFormat, NoEncryption,
                                                          load_der_private_key, load_der_public_key)

REGIONS = {"us": "https://api.coros.com/coros", "eu": "https://apieu.coros.com/coros",
           "cn": "https://apicn.coros.com/coros", "sg": "https://apisg.coros.com/coros"}
APP_KEY = b"3475792298363620"
IV = b"weloop3_2015_03#"
APP_VERSION = 1125929972137984
VERSION_CODE = "407081000"
SETTING_SCOPE = "CAEQARgBIAEoATABOAFAAQ=="
TWELVE_HOUR = {"US", "CA", "AU", "NZ", "PH", "IN", "MX", "CO", "EG", "SA", "PK", "MY"}


class AccountError(Exception):
    """Sign-in or key problem, worded for the person running it."""


def _aes(key):
    return Cipher(algorithms.AES(key), modes.CBC(IV))


def login_field(value):
    """The mobile app's field cipher: repeating XOR with the app key, then AES-128-CBC."""
    clear = bytes(b ^ APP_KEY[i % 16] for i, b in enumerate(value.encode()))
    padder = padding.PKCS7(128).padder()
    enc = _aes(APP_KEY).encryptor()
    return base64.b64encode(enc.update(padder.update(clear) + padder.finalize()) + enc.finalize()).decode()


def local_zone():
    try:
        path = os.path.realpath("/etc/localtime")
        return path.split("/zoneinfo/", 1)[1] if "/zoneinfo/" in path else "UTC"
    except OSError:
        return "UTC"


def utc_quarter_hours():
    return int(datetime.now().astimezone().utcoffset().total_seconds() / 900)


def _headers(install_id):
    prefix = json.dumps({
        "appVersion": APP_VERSION, "clientType": 1, "language": "en-US", "mobileName": install_id, "releaseType": 1,
        "systemDisplayId": "c" + hashlib.sha256(install_id.encode()).hexdigest(), "systemVersion": "16",
        "timezone": utc_quarter_hours()}, separators=(",", ":"))
    suffix = json.dumps({"userSettingScope": SETTING_SCOPE, "versionCode": VERSION_CODE}, separators=(",", ":"))
    return {"Accept": "application/json, text/plain, */*", "Content-Type": "application/json",
            "YFHeader": f'{prefix[:-1]},"userId":0,{suffix[1:]}', "app-state": "foreground",
            "request-time": str(int(time.time() * 1000))}


def login(email, password, region, install_id, country="US", post=requests.post):
    """Sign in as the mobile app does and return the reply's data. Nothing is stored here."""
    if region not in REGIONS:
        raise AccountError("Choose your COROS account region: us, eu, cn or sg.")
    digest = hashlib.md5(password.encode()).hexdigest()  # noqa: S324 - the digest COROS's own clients send
    place = (f"DomainRegion(simMcc=310,countryCode={country},timeZoneId={local_zone()},"
             f"language=en,countryIso={country.lower()})")

    def attempt(check):
        body = {"account": login_field(email), "accountType": 2, "appKey": APP_KEY.decode(), "checkStatus": check,
                "clientType": 1, "hasHrCalibrated": 0, "kbValidity": 0, "pwd": login_field(digest),
                "region": place, "skipValidation": False}
        try:
            resp = post(REGIONS[region] + "/user/login", json=body, headers=_headers(install_id), timeout=(8, 35))
        except requests.RequestException as exc:
            raise AccountError("Cannot reach COROS. Check the connection and the region.") from exc
        if resp.status_code != 200:
            raise AccountError(f"COROS sign-in failed (HTTP {resp.status_code}).")
        try:
            reply = resp.json()
        except ValueError:
            raise AccountError("COROS returned an unreadable sign-in reply.") from None
        return reply if isinstance(reply, dict) else {}

    reply = attempt(1)
    result = str(reply.get("result") or reply.get("apiCode") or "")
    if result == "1115":  # Already signed in elsewhere: the app's own next step is the same request with checkStatus 0.
        reply = attempt(0)
        result = str(reply.get("result") or reply.get("apiCode") or "")
    if result != "0000" or not isinstance(reply.get("data"), dict):
        message = str(reply.get("message") or "COROS rejected the sign-in.").strip()[:200]
        raise AccountError(f"{message} (COROS {result or 'unknown'})")
    return reply["data"]


def _b64(value, limit):
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError
    return base64.b64decode(value.replace("\r", "").replace("\n", ""), validate=True)


def decode_key(data):
    """Open the key envelope of a sign-in reply: AES-128-CBC with the reply's own key, then
    repeating XOR. Returns what a watch sign-in needs and nothing else."""
    try:
        user = int(str(data["userId"]))
        secret = data["appEncKey"].encode()
        if not 1 <= user <= 0xFFFFFFFFFFFFFFFF or len(secret) != 16:
            raise ValueError
        dec = _aes(secret).decryptor()
        unpadder = padding.PKCS7(128).unpadder()
        clear = unpadder.update(dec.update(_b64(data["userKey"], 16_000)) + dec.finalize()) + unpadder.finalize()
        info = json.loads(bytes(b ^ secret[i % 16] for i, b in enumerate(clear)))
        if int(str(info["userId"])) != user:
            raise ValueError
        private = load_der_private_key(_b64(info["privateKey"], 10_000), None)
        public = load_der_public_key(_b64(info["publicKey"], 2_000))
        if (not isinstance(private, rsa.RSAPrivateKey) or private.key_size != 2048
                or private.public_key().public_numbers() != public.public_numbers()):
            raise ValueError
        unit = data["unit"]
        switch = (data.get("userProfile") or {}).get("dataCollectSwitch")
        if unit not in (0, 1) or type(switch) is not int or not 0 <= switch <= 0xFFFFFFFF:
            raise ValueError
        issued = info.get("createTime")
        der = private.private_bytes(Encoding.DER, PrivateFormat.TraditionalOpenSSL, NoEncryption())
        return {"version": 1, "user": str(user), "private": base64.b64encode(der).decode(), "unit": unit,
                "switch": switch, "issued": int(issued) if str(issued).isdigit() else None}
    except Exception:  # Crypto and JSON errors can carry key fragments.
        raise AccountError("COROS did not provide a usable watch key. Sign in again.") from None


def crc32_mpeg2(data):
    crc = 0xFFFFFFFF
    for byte in data:
        crc ^= byte << 24
        for _ in range(8):
            crc = ((crc << 1) ^ (0x04C11DB7 if crc & 0x80000000 else 0)) & 0xFFFFFFFF
    return crc


def crc16(data):
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ (0x1021 if crc & 0x8000 else 0)) & 0xFFFF
    return crc


def describe(reply):
    """Status, flags, key checksum and reason of a sign-in reply; the nonce and account bytes are left out."""
    if len(reply) != 17:
        return f"{len(reply)}-byte reply"
    flags = reply[9]
    return (f"status {reply[0] & 7}, {'key' if flags & 1 else 'no key'}, auth type {(flags >> 1) & 1}, "
            f"{'challenge' if flags & 4 else 'no challenge'}, key {int.from_bytes(reply[7:9], 'little'):04X}, "
            f"reason {reply[10]}")


OTHER_ACCOUNT = "This watch is paired to a different COROS account than the one you signed in with."
NO_KEY = "The watch holds no account key to check. Connect it to the COROS app once, then try again."
MISMATCH = "The watch reports a different key than the one COROS returned. Nothing was signed."
REFUSALS = {1: "The watch's sign-in request timed out. Try again.", 9: "The watch's sign-in request timed out. Try again.",
            4: "The watch did not accept the key and cleared its own. Connect the watch to the COROS app once, then try again.",
            11: NO_KEY}


class WatchAuth:
    """Builds the two SystemBind messages. The watch erases its stored key when a signature
    fails against it, so `signed` refuses every challenge it does not fully recognise."""

    def __init__(self, key, hour24=False, now=None):
        try:
            self.user = int(key["user"]).to_bytes(8, "little")
            self.key = load_der_private_key(base64.b64decode(key["private"]), None)
            if key["version"] != 1 or not isinstance(self.key, rsa.RSAPrivateKey) or self.key.key_size != 2048:
                raise ValueError
            numbers = self.key.public_key().public_numbers()
            modulus = numbers.n.to_bytes((numbers.n.bit_length() + 7) // 8, "big")
            exponent = numbers.e.to_bytes((numbers.e.bit_length() + 7) // 8, "big")
            # The checksum some watches report for the key they hold (challenge bytes 7-8).
            self.key_id = crc16(struct.pack("<HH", len(modulus), len(exponent)) + modulus + exponent)
            profile = bytearray(17)
            profile[0] = 1
            struct.pack_into("<I", profile, 1, crc32_mpeg2(self.user))
            struct.pack_into("<I", profile, 5, int(time.time() if now is None else now))
            profile[9] = utc_quarter_hours() & 255
            profile[11] = 0x20 | (1 if hour24 else 0) | (key["unit"] << 1)
            struct.pack_into("<I", profile, 12, key["switch"])
            profile[16] = 0x80  # Check only: never activate, pair or reset.
            self.base = bytes(profile)
        except Exception:
            raise AccountError("The saved watch key is invalid. Sign in again.") from None

    def signed(self, challenge):
        if len(challenge) != 17:
            raise AccountError(f"Unexpected sign-in reply from the watch ({describe(challenge)}).")
        status, flags = challenge[0] & 7, challenge[9]
        if status == 2:
            raise AccountError(OTHER_ACCOUNT)
        if status != 5 or flags & 7 != 5:  # Needs: a stored key, RSA auth, a nonce to sign.
            raise AccountError(f"{NO_KEY} ({describe(challenge)})")
        reported = int.from_bytes(challenge[7:9], "little")
        if reported not in (0, self.key_id):
            raise AccountError(f"{MISMATCH} ({describe(challenge)})")
        nonce = challenge[11:15]
        signature = self.key.sign(nonce + self.user, rsa_padding.PKCS1v15(), hashes.SHA256())
        return self.base + bytes([0, 1, 0x10, 1, 0, 0x11, 0, 0x0C]) + signature + self.user + nonce

    @staticmethod
    def check(bound):
        if len(bound) == 17 and bound[0] & 7 == 1:
            return
        if len(bound) == 17 and (bound[0] & 7 == 2 or bound[10] == 3):
            raise AccountError(OTHER_ACCOUNT)
        reason = REFUSALS.get(bound[10] if len(bound) == 17 else None, "The watch rejected the sign-in.")
        raise AccountError(f"{reason} ({describe(bound)})")
