"""Read-only check that a COROS watch speaks the protocol this package expects.

    python -m openhealth.corosble.probe            # key, connect, sign in, read the first blocks
    python -m openhealth.corosble.probe --recent   # the daily file and the newest activities
    python -m openhealth.corosble.probe --full     # both files to the end
    python -m openhealth.corosble.probe --scan     # only list watches in range

It signs in to the watch and reads; it never sets, sends, acknowledges or deletes
anything there. Everything it saves goes to a folder that git ignores.
"""

import argparse
import asyncio
import getpass
import json
import locale
import os
import re
import secrets
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from . import account, protocol, session as link_session
from .sync import fetch, written
from .account import AccountError
from .protocol import ProtocolError

FILES = {protocol.DAILY_FILE: "daily history", protocol.SPORT_FILE: "activities"}


def say(text=""):
    print(text, flush=True)


def private_open(path):
    return os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb")


def private_write(path, data):
    with private_open(path) as handle:
        handle.write(data)


def vault(folder):
    path = folder / "vault.key"
    if not path.exists():
        private_write(path, Fernet.generate_key())
    return Fernet(path.read_bytes())


def load_key(folder):
    path = folder / "watch-key.sealed"
    if not path.exists():
        return None
    try:
        return json.loads(vault(folder).decrypt(path.read_bytes()))
    except (InvalidToken, ValueError):
        raise AccountError(f"Cannot open the saved watch key. Delete {path} and sign in again.") from None


def fetch_key(folder, region, country):
    say("Sign in to COROS once to fetch the key your watch checks.")
    say("The password is sent only to COROS and is not saved. Your phone's COROS app may be signed out.")
    email = input("COROS email: ").strip()
    password = getpass.getpass("COROS password (hidden): ")
    install = folder / "install-id"
    if not install.exists():
        private_write(install, secrets.token_hex(16).encode())
    key = account.decode_key(account.login(email, password, region, install.read_text().strip(), country))
    private_write(folder / "watch-key.sealed", vault(folder).encrypt(json.dumps(key).encode()))
    return key


def local_time(seconds):
    return datetime.fromtimestamp(seconds, UTC).astimezone().strftime("%Y-%m-%d %H:%M")


def inspect(index, total, data):
    """What the bytes read so far look like, without decoding any health values."""
    records, markers = protocol.walk_records(data)
    kinds = Counter(kind for _, kind, _ in records)
    now = datetime.now(UTC).timestamp()
    facts = {"file": index, "total_bytes": total, "read_bytes": len(data), "pages_with_marker": markers,
             "records": len(records), "kinds": {str(k): n for k, n in sorted(kinds.items())}}
    times = []
    if index == protocol.DAILY_FILE:
        beats = [(int.from_bytes(body[:3], "little") * 60 + protocol.MOBILE_EPOCH, body[3])
                 for _, kind, body in records if kind == 1 and len(body) >= 5]
        plausible = [t for t, bpm in beats if 25 <= bpm <= 230]
        times = [t for t in plausible if now - 10 * 365 * 86400 < t < now + 86400]
        facts |= {"heart_rate_minutes": len(beats), "plausible_heart_rates": len(plausible),
                  "sleep_events": sum(1 for _, kind, body in records if kind == 4 and len(body) == 5),
                  "measurements": sum(1 for _, kind, _ in records if kind == 8)}
    else:
        starts = sorted({int.from_bytes(body[1:5], "little") + protocol.MOBILE_EPOCH
                         for _, kind, body in records if kind == 4 and len(body) >= 17 and body[0] == 0})
        times = [t for t in starts if now - 10 * 365 * 86400 < t < now + 86400]
        facts |= {"activity_starts": len(starts), "series_records": sum(1 for _, kind, _ in records if kind == 8)}
    if times:
        facts |= {"first_time": local_time(min(times)), "last_time": local_time(max(times))}
    return facts


async def read_file(session, index, path, reading, full=False, recent=0, progress=lambda done, size: None):
    """Reads the first block, the whole file (`full`) or the newest `recent` bytes written,
    saving to `path` block by block. `reading` receives total, start and the data so far,
    so a read that stops part-way still leaves what it got."""
    total, block = await fetch(session, index, 0)
    start, end = 0, min(len(block), total)
    if full:
        end = total
    elif recent:
        end = await written(session, index, total, block)
        start = max(0, end - recent) // protocol.PAGE * protocol.PAGE
    reading |= {"total": total, "start": start, "end": end, "data": bytearray()}
    data = reading["data"]
    with private_open(path) as out:
        while start + len(data) < end:
            offset = start + len(data)
            if offset:
                remaining, block = await fetch(session, index, offset)
                if offset + remaining < total:
                    raise ProtocolError("The watch's file changed during the read. Run the probe again.")
            piece = block[:end - offset]
            out.write(piece)
            out.flush()
            data.extend(piece)
            if end - start > len(piece):
                progress(len(data), end - start)


async def examine(session, auth, folder, confirm, report, full=False, stamp=None, recent=0):
    """Sign in, read today's totals and the files, filling `report` as it goes. Returns whether it passed."""
    stamp = stamp or datetime.now().strftime("%Y%m%d-%H%M%S")
    checks = report.setdefault("checks", {})

    say("\n3. Watch sign-in")
    challenge = await session.exchange(protocol.BIND, auth.base, 20, private=True)
    report["challenge"] = account.describe(challenge)
    say(f"   Watch asked: {report['challenge']}")
    signed = auth.signed(challenge)  # Refuses a challenge it does not recognise or one naming another key.
    if int.from_bytes(challenge[7:9], "little"):
        say("   The watch holds the same key COROS returned. Signing in.")
    else:
        say("   This watch does not say which key it holds. A wrong key makes it clear its own.")
        if not confirm():
            say("   Stopped before signing. Nothing was sent.")
            return False
        # A challenge expires within seconds, so the one answered is requested after the pause.
        challenge = await session.exchange(protocol.BIND, auth.base, 20, private=True)
        signed = auth.signed(challenge)
    bound = await session.exchange(protocol.BIND, signed, min(240, session.link.max_write), private=True)
    report["bind"] = account.describe(bound)
    auth.check(bound)
    checks["sign_in"] = True
    say("   Signed in.")

    say("\n4. Today's totals")
    try:
        report["today"] = protocol.pedometer(await session.exchange(protocol.PEDOMETER, b"\0", 20))
        checks["today"] = True
        say(f"   {report['today']['steps']} steps, {report['today']['kcal']} kcal. Compare the steps with the watch face.")
    except ProtocolError as exc:
        checks["today"] = False
        report["today_error"] = str(exc)
        say(f"   Not read: {exc}")

    report["files"] = []
    for step, (index, label) in enumerate(FILES.items(), 5):
        say(f"\n{step}. File {index} ({label})")
        path = folder / f"file{index}-{stamp}.bin"
        reading, shown, failure = {}, [], None
        try:
            await read_file(session, index, path, reading, full or bool(recent and index == protocol.DAILY_FILE),
                            recent if index == protocol.SPORT_FILE else 0,
                            lambda done, size: shown.append(print(f"\r   {done:,} of {size:,} bytes", end="", flush=True)))
        except ProtocolError as exc:
            failure = str(exc)
        if shown:
            say()
        data = bytes(reading.get("data", b""))
        if not data:
            path.unlink(missing_ok=True)
            checks[f"file_{index}"] = False
            report["files"].append({"file": index, "error": failure})
            say(f"   Not read: {failure}")
            continue
        total, start = reading["total"], reading["start"]
        facts = inspect(index, total, data) | {"from_byte": start, "to_byte": start + len(data)}
        if failure:
            facts["error"] = failure
        report["files"].append(facts)
        checks[f"file_{index}"] = not failure and facts["pages_with_marker"] > 0 and facts["records"] > 0
        say(f"   {total:,} bytes on the watch. Read bytes {start:,} to {start + len(data):,}; every block's checksum passed.")
        if failure:
            say(f"   Stopped early, and what was read is saved: {failure}")
        say(f"   {facts['pages_with_marker']} page markers, {facts['records']} records, kinds {facts['kinds']}")
        if "first_time" in facts:
            say(f"   Covers {facts['first_time']} to {facts['last_time']}")
        if index == protocol.DAILY_FILE:
            say(f"   {facts['plausible_heart_rates']} of {facts['heart_rate_minutes']} heart-rate minutes plausible, "
                f"{facts['sleep_events']} sleep events, {facts['measurements']} measurements")
        else:
            say(f"   {facts['activity_starts']} activity starts, {facts['series_records']} series records")
    return all(checks.get(name) for name in ("sign_in", "today", f"file_{protocol.DAILY_FILE}"))


async def choose(name):
    say("\n1. Looking for COROS watches (up to 25 seconds)")
    found = await link_session.scan()
    if not found:
        found = await link_session.held()
        if found:
            say("   Not advertising, but already connected to this computer.")
    if not found:
        raise ProtocolError(
            "No COROS watch is advertising. A watch stops advertising while something is connected to it, so:\n"
            "  1. Turn Bluetooth off on your phone in Settings (the Control Center button only pauses it), "
            "or force-quit the COROS app.\n"
            "  2. Press a button on the watch to wake it and keep it next to this computer.\n"
            "  3. Run this again. If it still isn't found, restart the watch.")
    for number, (_, label, rssi) in enumerate(found, 1):
        say(f"   {number}. {label} ({rssi} dBm)")
    if name:
        match = [row for row in found if row[1] == name]
        if not match:
            raise ProtocolError(f"{name} was not among them.")
        return match[0]
    if len(found) == 1:
        return found[0]
    return found[int(input("Which watch? Number: ")) - 1]


async def run(args, folder):
    if args.scan:
        await choose(None)
        return 0
    key = load_key(folder)
    if key is None or args.login:
        key = fetch_key(folder, args.region, args.country)
        say(f"Watch key saved (account ending {key['user'][-4:]}).")
        if args.login:
            return 0
    device, label, _ = await choose(args.name)

    say(f"\n2. Connecting to {label}")
    link = link_session.BleakLink()
    try:
        await link.open(device)
    except ProtocolError:
        await link.close()
        raise
    except Exception as exc:  # bleak and OS Bluetooth errors: report the kind, not device details.
        await link.close()
        raise ProtocolError(f"Could not connect ({type(exc).__name__}). Keep the watch awake and next to this "
                            "computer, with your phone's Bluetooth off, then try again.") from None
    capture = []
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    info = dict(link.info)
    if info.get("serial"):
        info["serial"] = "…" + info["serial"][-4:]
    say(f"   Model {info.get('model', '?')}, firmware {info.get('software') or info.get('firmware') or '?'}, "
        f"battery {info.get('battery', '?')}%, write size {link.max_write}")
    passed = False
    report = {}
    try:
        auth = account.WatchAuth(key, hour24=args.clock == 24)
        confirm = (lambda: True) if args.yes else (
            lambda: input("   Sign in to the watch with this key? [y/N] ").strip().lower() == "y")
        passed = await examine(link_session.Session(link, capture), auth, folder, confirm, report, args.full, stamp,
                               int(args.recent * 1_000_000))
    except (ProtocolError, AccountError) as exc:
        report["error"] = str(exc)
        say(f"\nStopped: {exc}")
    finally:
        await link.close()
        report |= {"watch": re.sub(r"\s+[0-9A-Fa-f]{4,8}$", "", label), "device": info, "passed": passed,
                   "full": args.full, "recent_mb": args.recent, "at": stamp}
        private_write(folder / f"report-{stamp}.json", json.dumps(report, indent=1).encode())
        private_write(folder / f"capture-{stamp}.jsonl", "".join(json.dumps(row) + "\n" for row in capture).encode())
    say(f"\n{'PASS' if passed else 'NOT PASSED'}. Report and raw data: {folder}")
    return 0 if passed else 1


def default_country():
    try:
        code = (locale.getlocale()[0] or os.environ.get("LANG", "")).split(".")[0]
        return code.split("_")[1].upper() if "_" in code else "US"
    except (IndexError, ValueError):
        return "US"


def main(argv=None):
    country = default_country()
    parser = argparse.ArgumentParser(prog="python -m openhealth.corosble.probe", description=__doc__.split("\n\n")[0])
    parser.add_argument("--region", choices=sorted(account.REGIONS), default="us", help="COROS account region (default us)")
    parser.add_argument("--dir", default=".preview/coros-probe", help="where the key, report and raw data are kept")
    parser.add_argument("--scan", action="store_true", help="only list COROS watches in range")
    parser.add_argument("--login", action="store_true", help="only fetch and save the watch key")
    parser.add_argument("--name", help="exact advertised name of the watch to use")
    amount = parser.add_mutually_exclusive_group()
    amount.add_argument("--full", action="store_true", help="read both files to the end (the activity file can take 40 minutes)")
    amount.add_argument("--recent", type=float, nargs="?", const=3.0, default=0, metavar="MB",
                        help="read the daily file and the newest activities, 3 MB unless a size is given")
    parser.add_argument("--yes", action="store_true", help="sign in to the watch without asking")
    parser.add_argument("--clock", type=int, choices=(12, 24), default=12 if country in account.TWELVE_HOUR else 24,
                        help="your watch's time format, sent as the phone app sends it")
    parser.add_argument("--country", default=country, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    folder = Path(args.dir)
    folder.mkdir(parents=True, exist_ok=True)
    os.chmod(folder, 0o700)
    try:
        return asyncio.run(run(args, folder))
    except (ProtocolError, AccountError) as exc:
        say(f"\nStopped: {exc}")
        return 1
    except KeyboardInterrupt:
        say("\nCancelled.")
        return 130
    except ImportError:
        say("Bluetooth support is not installed. Run: uv pip install 'bleak>=3.1,<4'")
        return 1
    except Exception as exc:
        if not type(exc).__module__.startswith("bleak"):
            raise
        reason = getattr(getattr(exc, "reason", None), "name", "")
        say("\nStopped: " + {
            "POWERED_OFF": "Bluetooth is turned off on this computer. Turn it on and run this again.",
            "DENIED_BY_USER": "This terminal is not allowed to use Bluetooth. Allow it in System Settings → "
                              "Privacy & Security → Bluetooth, then run this again.",
        }.get(reason, f"This computer's Bluetooth is not available ({reason or type(exc).__name__})."))
        return 1


if __name__ == "__main__":
    sys.exit(main())
