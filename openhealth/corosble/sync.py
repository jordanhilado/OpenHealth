"""Reads what is new on a COROS watch and files it as daily readings and activities.

`gather` talks to the watch and returns a payload; `apply` turns a payload into records.
They are separate so that a computer near the watch can gather for a server that is not.
Nothing here writes to the watch or acknowledges a read.
"""

import asyncio
import base64
import io
import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .. import store
from ..model import LAP_FIELDS, STAT_FIELDS, Problem
from . import account, daily, protocol, session as link_session
from .protocol import ProtocolError

RETRIES = 4
SETTLE = 1.5
RECENT = 3_000_000  # First read of the activity store: about a month of daily runs.
MOST = 8_000_000  # Most of either file read over one connection.
SCAN = 12
STALE = 86400  # An activity still open this long after its last record will never be finished.
LIMIT = 1500  # Seconds one read may take: 8 MB at the rate a watch sends, and the search for it.


class Away(Problem):
    """No watch to talk to. Expected whenever the phone app holds the connection."""

    def __init__(self, message=None):
        super().__init__(message or "No COROS watch is in range and free. A watch stops advertising while your phone's "
                         "COROS app is connected, so turn off the phone's Bluetooth or close that app, wake the "
                         "watch and sync again.", 409)


class Blocked(Problem):
    """The system stopped this program from using Bluetooth at all."""

    def __init__(self):
        super().__init__("The system did not let OpenHealth use Bluetooth. On a Mac, start OpenHealth from Terminal and "
                         "allow Bluetooth when asked. Otherwise run 'openhealth watch' on a computer near the watch.", 409)


async def fetch(session, index, offset):
    """One verified block. A packet lost on the way fails the block, so it is asked for again."""
    for attempt in range(RETRIES):
        try:
            return await session.block(index, offset)
        except link_session.Disconnected:
            raise
        except ProtocolError:
            if attempt == RETRIES - 1:
                raise
            await asyncio.sleep(SETTLE)  # The rest of the abandoned block arrives and is dropped.


def page_number(block):
    """The running number the watch gives each page it writes, or None where no page starts."""
    return int.from_bytes(block[7:11], "little") if len(block) >= 11 and block[2:4] == b"\xa5\x5a" else None


async def written(session, index, total, first):
    """Bytes of the file that hold pages numbered in a row from its start.
    The activity file is the watch's whole store; what it has written ends where the numbering breaks."""
    base = page_number(first)
    if base is None:
        return total
    low, high = 0, total // protocol.PAGE - 1
    while low < high:
        middle = (low + high + 1) // 2
        _, block = await fetch(session, index, middle * protocol.PAGE)
        if page_number(block) == base + middle:
            low = middle
        else:
            high = middle - 1
    return (low + 1) * protocol.PAGE


async def read_whole(session, index):
    total, block = await fetch(session, index, 0)
    data = bytearray(block[:total])
    while len(data) < min(total, MOST):
        remaining, block = await fetch(session, index, len(data))
        if len(data) + remaining < total:
            raise ProtocolError("The watch's file changed during the read.")
        data.extend(block[:total - len(data)])
    return bytes(data)


async def read_new(session, state, out):
    """The activity store from where the last read stopped, or its newest part the first time.
    Fills `out` as it goes, so a read cut short keeps the whole pages it got."""
    total, first = await fetch(session, protocol.SPORT_FILE, 0)
    base = page_number(first)
    out.update(sport_base=base, sport_from=0, sport=bytearray(), sport_cut=False)
    if base is None:
        return
    # The page the last read stopped on is found by its number, so it is still found after the watch
    # has dropped its oldest pages and everything has moved up.
    cursor = None
    if isinstance(state.get("cursor"), int) and isinstance(state.get("base"), int):
        cursor = (state["base"] + state["cursor"] // protocol.PAGE - base) * protocol.PAGE
    for start in ([cursor] if cursor is not None and 0 <= cursor < total else []) + [None]:
        if start is None:
            start = max(0, await written(session, protocol.SPORT_FILE, total, first) - RECENT) // protocol.PAGE * protocol.PAGE
        out.update(sport_from=start, sport=bytearray(), sport_cut=True)  # Cut short, until the end is reached.
        offset = start
        while offset < total and len(out["sport"]) < MOST:
            block = first if offset == 0 else (await fetch(session, protocol.SPORT_FILE, offset))[1]
            pages = [block[at:at + protocol.PAGE] for at in range(0, len(block), protocol.PAGE)]
            kept = 0
            for page in pages:
                if page_number(page) != base + (offset + kept) // protocol.PAGE or len(page) != protocol.PAGE:
                    break
                out["sport"].extend(page)
                kept += len(page)
            offset += kept
            if kept < len(block) or not kept or offset >= total:
                out["sport_cut"] = False
                break
        if out["sport"]:
            return


class Signer:
    """Answers the watch's sign-in challenge with the key held here."""

    def __init__(self, key, hour24=False):
        self.key, self.hour24, self.auth = key, hour24, None

    async def base(self):
        self.auth = account.WatchAuth(self.key, self.hour24)
        return self.auth.base

    async def sign(self, base, challenge):
        return self.auth.signed(challenge)


def sign_for(key, hour24, base, challenge):
    """Signs a challenge another computer relayed, for a first message this server issued moments ago."""
    issued = int.from_bytes(base[5:9], "little") if len(base) == 17 else 0
    auth = account.WatchAuth(key, hour24, now=issued)
    if auth.base != base or abs(time.time() - issued) > 120:
        raise Problem("That watch sign-in was not started by this server, or has expired. Start again.", 409)
    return auth.signed(challenge)


async def gather(link, signer, state):
    """Signs in on an open link and reads today's totals, the daily file and new activities."""
    session = link_session.Session(link)
    base = await signer.base()
    challenge = await session.exchange(protocol.BIND, base, 20, private=True)
    signed = await signer.sign(base, challenge)
    account.WatchAuth.check(await session.exchange(protocol.BIND, signed, min(240, link.max_write), private=True))
    out = {"read": int(time.time()), "notes": [],
           "device": {k: str(v)[:60] for k, v in getattr(link, "info", {}).items() if k in ("model", "software", "battery")}}
    try:
        out["today"] = protocol.pedometer(await session.exchange(protocol.PEDOMETER, b"\0", 20))
        # A file the phone app has just collected is empty, and the watch answers with no block at all.
        out["daily"] = await read_whole(session, protocol.DAILY_FILE)
    except link_session.Disconnected:
        raise
    except ProtocolError as exc:
        out.setdefault("daily", b"")
        if "header" not in str(exc):
            out["notes"].append(f"Daily history not read: {exc}")
    try:
        await read_new(session, state or {}, out)
    except ProtocolError as exc:
        out["notes"].append(f"Activities read in part: {exc}")
    out["sport"] = bytes(out.get("sport", b""))
    return out


async def reach(name=None, seconds=SCAN):
    """An open link to the named watch, or to the nearest one when none has been read before.
    Once a watch is known, no other is ever signed in to. Raises Away when it does not answer."""
    found = await link_session.scan(seconds) or await link_session.held()
    chosen = [row for row in found if row[1] == name] if name else found
    if not chosen:
        raise Away()
    link = link_session.BleakLink()
    try:
        await link.open(chosen[0][0])
    except BaseException:
        await link.close()
        raise
    return link, chosen[0][1]


def bluetooth():
    """Whether this computer can try Bluetooth at all. OPENHEALTH_BLUETOOTH=0 says it should not."""
    if os.environ.get("OPENHEALTH_BLUETOOTH") == "0":
        return False
    try:
        import bleak  # noqa: F401
        return True
    except ImportError:
        return False


def pack(payload):
    """A payload as JSON can carry it."""
    return payload | {name: base64.b64encode(payload.get(name) or b"").decode() for name in ("daily", "sport")}


def unpack(data):
    """A payload from JSON, checked: it can come from another computer."""
    try:
        today, device = data.get("today") or {}, data.get("device") or {}
        out = {"read": int(data["read"]), "sport_from": int(data.get("sport_from") or 0), "sport_cut": bool(data.get("sport_cut")),
               "sport_base": None if data.get("sport_base") is None else int(data["sport_base"]),
               "notes": [str(note)[:300] for note in (data.get("notes") or [])[:4]],
               "device": {k: str(device[k])[:60] for k in ("model", "software", "battery") if k in device},
               "today": {k: int(today[k]) for k in ("steps", "kcal", "month", "day") if k in today}}
        out |= {name: base64.b64decode(data.get(name) or "", validate=True) for name in ("daily", "sport")}
        if max(len(out["daily"]), len(out["sport"])) > MOST + protocol.PAGE or out["sport_from"] < 0:
            raise ValueError
        return out
    except (AttributeError, KeyError, TypeError, ValueError):
        raise Problem("That is not a watch read this server understands.") from None


def run(work):
    """Runs Bluetooth work to completion, turning its failures into messages for the owner."""
    try:
        return asyncio.run(work)
    except Problem:
        raise
    except ImportError:
        raise Problem("Bluetooth support is not installed on this computer. Install it with "
                      "pip install 'openhealth-tracker[watch]', or run 'openhealth watch' on a computer near the watch.", 409) from None
    except (ProtocolError, account.AccountError) as exc:
        raise Problem(str(exc), 502) from None
    except (TimeoutError, asyncio.TimeoutError):
        raise Problem("The watch stopped answering. Keep it awake and close, then sync again.", 502) from None
    except Exception as exc:
        if not type(exc).__module__.startswith("bleak"):
            raise
        reason = getattr(getattr(exc, "reason", None), "name", "")
        raise Problem({
            "POWERED_OFF": "Bluetooth is turned off on this computer.",
            "DENIED_BY_USER": "This program is not allowed to use Bluetooth. Allow it in the system's privacy settings.",
        }.get(reason, f"Bluetooth failed on this computer ({reason or type(exc).__name__})."), 502) from None


async def collect(key, hour24, state, name=None):
    """Finds the watch, reads it and lets go. Returns (payload, the watch's advertised name)."""
    link, label = await reach(name)
    try:
        return await gather(link, Signer(key, hour24), state), label
    finally:
        await link.close()


def read_watch(key, hour24, state, name=None):
    """`collect`, run in a process of its own. A system that forbids a program Bluetooth ends that
    program on the spot, and the server must outlive that. The key goes to the child on its input."""
    if getattr(sys, "frozen", False):
        return run(collect(key, hour24, state, name))
    request = json.dumps({"key": key, "hour24": hour24, "name": name,
                          "state": {k: state[k] for k in ("base", "cursor") if k in (state or {})}})
    try:
        done = subprocess.run([sys.executable, "-m", "openhealth.corosble.sync"], input=request, text=True,
                              capture_output=True, timeout=LIMIT, cwd=Path(__file__).resolve().parents[2])
    except subprocess.TimeoutExpired:
        raise Problem("The watch stopped answering. Keep it awake and close, then sync again.", 502) from None
    if done.returncode < 0:
        raise Blocked()
    try:
        reply = json.loads(done.stdout.strip().splitlines()[-1])
        if "error" in reply:
            raise Away() if reply.get("away") else Problem(str(reply["error"]), int(reply.get("status") or 502))
        return unpack(reply["payload"]), reply["watch"]
    except (ValueError, KeyError, IndexError, TypeError):
        raise Problem("Reading the watch failed unexpectedly; see the server's log.", 502) from None


def child():
    """The other end of `read_watch`: one request on input, one line of JSON on output."""
    request = json.loads(sys.stdin.read())
    try:
        payload, label = run(collect(request["key"], request["hour24"], request["state"], request.get("name")))
        reply = {"payload": pack(payload), "watch": label}
    except Problem as exc:
        reply = {"error": str(exc), "status": exc.status, "away": isinstance(exc, Away)}
    print(json.dumps(reply), flush=True)


def _activity(run, a, zone, source):
    from .. import ingest
    number = lambda value: value if isinstance(value, (int, float)) and value == value and abs(value) < 1e8 else None
    positive = lambda value: number(value) if number(value) and value > 0 else None
    data = {"duration": a["seconds"] / 60, "elapsed_seconds": positive(a.get("elapsed")),
            "distance": a["distance"] / 1000 if positive(a.get("distance")) else None,
            "avg_hr": positive(a.get("avg_hr")), "max_hr": positive(a.get("max_hr")), "kcal": number(a.get("kcal")),
            "elevation": number(a.get("ascent")), "cadence": positive(a.get("cadence")), "power": positive(a.get("power")),
            "load": positive((a.get("stats") or {}).get("training_load")),
            "stats": {k: v for k, v in (a.get("stats") or {}).items() if k in STAT_FIELDS and number(v) is not None} or None,
            "laps": [{k: lap[k] for k in LAP_FIELDS if number(lap.get(k)) is not None}
                     for lap in (a.get("laps") or [])[:500] if isinstance(lap, dict)] or None}
    ingest.workout(run, source, datetime.fromtimestamp(a["start"], zone), a["sport"], data,
                   a.get("samples") or None, external=str(a["start"]))


def apply(run, payload, state, cache, zone, source):
    """Files a payload under `run`. Returns the next (state, cache): where the following read starts,
    and the last few days of readings, which later reads are joined to."""
    from . import sport
    db = run.db
    state = dict(state or {})
    read = int(payload.get("read") or time.time())
    for note in (payload.get("notes") or [])[:4]:
        run.warn(str(note)[:300])

    raw = payload.get("daily") or b""
    kept = None
    if raw:
        kept = store.archive(db, f"coros-watch-daily-{read}.bin", io.BytesIO(raw), source)
        old = state.get("daily_file")
        row = db.execute("SELECT content FROM files WHERE sha=?", (old,)).fetchone() if old and old != kept else None
        if row and raw.startswith(bytes(row[0])):  # The same recording, grown: the longer read replaces it.
            db.execute("UPDATE entries SET file=? WHERE file=?", (kept, old))
            db.execute("UPDATE runs SET file=? WHERE file=?", (kept, old))
            db.execute("DELETE FROM files WHERE sha=?", (old,))
        state["daily_file"] = kept
    readings = daily.merge(cache or {}, daily.read(raw, read), now=read)
    counts = {day: value for day, value in (state.get("counts") or {}).items()
              if day >= (datetime.fromtimestamp(read, UTC) - timedelta(days=5)).date().isoformat()}
    today = payload.get("today") or {}
    for shift in (0, -1, 1):  # The watch reports its own local month and day.
        day = (datetime.fromtimestamp(read, UTC) + timedelta(days=shift)).date()
        if (day.month, day.day) == (today.get("month"), today.get("day")):
            counts[day.isoformat()] = [read, int(today.get("steps") or 0), int(today.get("kcal") or 0)]
            break
    state["counts"] = counts
    run.file = kept
    for day, row in sorted(daily.days(readings, counts, read).items()):
        try:
            run.add("daily", day, source, row)
        except Problem as exc:
            run.warn(f"{day}: {exc}")

    data = payload.get("sport") or b""
    start = int(payload.get("sport_from") or 0)
    if data and start % protocol.PAGE == 0:
        run.file = store.archive(db, f"coros-watch-activities-{start}-{start + len(data)}.bin", io.BytesIO(data), source)
        sessions = sport.decode(data)
        waiting = []
        for a in sessions:
            if a.get("partial"):
                continue  # Its start lies before this read: an earlier read filed it whole, or it is older than the first.
            if not a.get("complete"):
                # Its end is still to come: it is being recorded, or this read stopped before reaching it.
                if payload.get("sport_cut") or read - a.get("end", a["start"]) < STALE:
                    waiting.append(a["offset"])
                continue
            try:
                _activity(run, a, zone, source)
            except (Problem, KeyError, TypeError, ValueError, OverflowError) as exc:
                run.warn(f"Activity at {datetime.fromtimestamp(a.get('start', 0), zone):%Y-%m-%d %H:%M} skipped: "
                         f"{exc if isinstance(exc, Problem) else 'unexpected values'}")
        # The last page is read again next time: the watch is still filling it.
        resume = min([len(data) - protocol.PAGE, *waiting])
        state.update(base=payload.get("sport_base"), cursor=start + max(0, resume) // protocol.PAGE * protocol.PAGE)
    run.file = run.file or kept
    device = payload.get("device") or {}
    if device.get("model"):
        state["device"] = {k: str(device[k])[:60] for k in ("model", "software", "battery") if k in device}
    if not sum(run.counts.values()) and not run.notes:
        run.notes.append("The watch had nothing new.")
    return state, {k: v for k, v in readings.items()}


if __name__ == "__main__":
    child()
