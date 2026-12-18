import hashlib
import hmac
import io
import os
import secrets
import sqlite3
import threading
import time
from collections import deque
from contextlib import closing, contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from flask import Flask, Response, g, jsonify, redirect, request, send_file, session
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

from . import coros, ingest, insights, model, portable, providers, services, store
from .model import Problem, integer, text, valid_day
from .sample import sample

MIB = 1024**2


def payload():
    data = request.get_json()
    if not isinstance(data, dict):
        raise Problem("Expected a JSON object.")
    return data


def upload():
    file = request.files.get("file")
    if not file or not file.filename:
        raise Problem("Choose a file.")
    return file


def password(value):
    if not isinstance(value, str) or not 12 <= len(value) <= 256 or not value.strip():
        raise Problem("Use a passphrase of 12 to 256 characters.")
    return value


def rows(db, *, traces=False):
    result = []
    for r in db.execute("SELECT * FROM entries ORDER BY rowid DESC"):
        item = store.item(r)
        if not traces and "trace" in item:
            item["trace"] = bool(item["trace"])
        result.append(item)
    return result


def history(db, limit=12, offset=0):
    return [dict(r) for r in db.execute("SELECT * FROM runs ORDER BY id DESC LIMIT ? OFFSET ?", (limit, offset))]


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def create_app(folder=None, origin=None):
    app = Flask(__name__)
    root = Path(folder or os.environ.get("OPENHEALTH_DATA", "data")).resolve()
    origin = (origin or os.environ.get("OPENHEALTH_ORIGIN", "http://127.0.0.1:8787")).rstrip("/")
    url = urlsplit(origin)
    loopback = url.hostname in ("127.0.0.1", "localhost")
    if not url.hostname or url.scheme not in ("https", "http") or (not loopback and url.scheme != "https") \
            or url.path or url.query or url.fragment or url.username or url.password:
        raise RuntimeError("OPENHEALTH_ORIGIN must be an HTTPS origin, or HTTP on localhost/127.0.0.1.")
    origins = {origin}
    if loopback and url.scheme == "http":
        origins.update({f"http://{host}:{url.port or 80}" for host in ("localhost", "127.0.0.1")})
    key = store.initialize(root)
    setup_code = root / "setup-code"
    require_code = not loopback or os.environ.get("OPENHEALTH_BIND", "127.0.0.1") != "127.0.0.1"
    if require_code and not setup_code.exists():
        with closing(store.connect(root)) as db:
            if not store.get(db, "owner"):
                with os.fdopen(os.open(setup_code, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as f:
                    f.write(secrets.token_urlsafe(20))
    app.config.update(SECRET_KEY=hmac.digest(key, b"openhealth-cookie", "sha256"), MAX_CONTENT_LENGTH=512 * MIB,
                      SESSION_COOKIE_NAME="openhealth", SESSION_COOKIE_HTTPONLY=True,
                      SESSION_COOKIE_SECURE=url.scheme == "https", SESSION_COOKIE_SAMESITE="Lax",
                      PERMANENT_SESSION_LIFETIME=timedelta(days=7), SESSION_REFRESH_EACH_REQUEST=False,
                      DATA=root, ORIGIN=origin)
    app.json.sort_keys = False
    failed = deque(maxlen=10)
    sync_lock = threading.Lock()
    login_lock = threading.Lock()

    @app.before_request
    def guard():
        if f"{url.scheme}://{request.host}" not in origins:
            raise Problem("Host does not match OPENHEALTH_ORIGIN.", 400)
        if request.endpoint in ("static", "index", "health"):
            return
        g.db = store.connect(root)
        g.owner = store.get(g.db, "owner")
        if request.path.startswith("/api/v1/"):
            value = request.headers.get("Authorization", "")
            client = g.db.execute("SELECT * FROM clients WHERE digest=?",
                                  (digest(value.removeprefix("Bearer ")),)).fetchone() if value.startswith("Bearer ") else None
            if not client:
                raise Problem("A valid personal app token is required.", 401)
            needed = "read" if request.method in ("GET", "HEAD") else "write"
            if client["scope"] not in (needed, "both"):
                raise Problem("The token does not have the required permission.", 403)
            g.client = client
            with g.db:
                g.db.execute("UPDATE clients SET used=? WHERE id=?", (store.now(), client["id"]))
            return
        if request.method not in ("GET", "HEAD"):
            if request.headers.get("X-OpenHealth") != "1" or request.headers.get("Origin", origin) not in origins:
                raise Problem("This request must come from OpenHealth.", 403)
        g.authed = bool(g.owner and session.get("version") == g.owner["version"] and session.get("sid"))
        if not g.authed and request.endpoint not in ("status", "setup", "login", "example"):
            raise Problem("Unlock your vault first.", 401)

    @app.teardown_request
    def close_db(exc):
        if db := g.pop("db", None):
            db.close()

    @app.after_request
    def protect(response):
        response.headers["Cache-Control"] = "no-store" if request.endpoint != "static" else "no-cache"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Permissions-Policy"] = "camera=(), geolocation=(), microphone=(self)"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; form-action 'self'")
        return response

    @app.errorhandler(Problem)
    def problem(exc):
        return jsonify(error=str(exc)), exc.status

    @app.errorhandler(HTTPException)
    def http_error(exc):
        return jsonify(error=exc.description), exc.code

    @app.errorhandler(sqlite3.OperationalError)
    def database_error(exc):
        app.logger.error("Storage error: %s", exc.sqlite_errorname)
        return jsonify(error="Storage unavailable. Check disk space, permissions and active imports."), 503

    @app.get("/")
    def index():
        return app.send_static_file("index.html")

    @app.get("/healthz")
    def health():
        return {"status": "ok"}

    @app.get("/api/session")
    def status():
        return {"configured": bool(g.owner), "unlocked": g.authed, "setup_code": require_code and not g.owner}

    def unlock(version):
        session.clear()
        session.update(version=version, sid=secrets.token_urlsafe(24))
        session.permanent = True
        return {"unlocked": True}

    @app.post("/api/setup")
    def setup():
        data = payload()
        chosen = {k: data[k] for k in ("name", "timezone", "units") if data.get(k) is not None}
        settings = model.profile({"name": None, "timezone": "UTC"} | chosen)
        with login_lock, g.db:
            if store.get(g.db, "owner"):
                raise Problem("A vault already exists. Sign in instead.", 409)
            if require_code and (not setup_code.exists() or not hmac.compare_digest(
                    digest(setup_code.read_text().strip()), digest(str(data.get("code", ""))))):
                raise Problem("Enter the setup code from the server's data directory.", 403)
            owner = {"hash": generate_password_hash(password(data.get("password"))), "version": secrets.token_hex(16)}
            store.put(g.db, "owner", owner)
            store.put(g.db, "profile", settings)
        setup_code.unlink(missing_ok=True)
        return unlock(owner["version"])

    @app.post("/api/login")
    def login():
        data = payload()
        with login_lock:
            if len(failed) == failed.maxlen and failed[0] > time.monotonic() - 60:
                raise Problem("Too many attempts. Try again in a minute.", 429)
            value = data.get("password")
            if not g.owner or not isinstance(value, str) or len(value) > 256 or not check_password_hash(g.owner["hash"], value):
                failed.append(time.monotonic())
                raise Problem("Incorrect passphrase.", 401)
            failed.clear()
        return unlock(g.owner["version"])

    @app.post("/api/logout")
    def logout():
        session.clear()
        return {"unlocked": False}

    @app.post("/api/password")
    def change_password():
        data = payload()
        if not check_password_hash(g.owner["hash"], str(data.get("current", ""))):
            raise Problem("Incorrect current passphrase.", 403)
        owner = {"hash": generate_password_hash(password(data.get("password"))), "version": secrets.token_hex(16)}
        with g.db:
            store.put(g.db, "owner", owner)
        return unlock(owner["version"])

    @app.post("/api/profile")
    def settings():
        profile = model.profile(store.get(g.db, "profile") | payload())
        with g.db:
            store.put(g.db, "profile", profile)
        return profile

    @app.post("/api/inference")
    def configure_inference():
        data = payload()
        if not check_password_hash(g.owner["hash"], str(data.get("password", ""))):
            raise Problem("Confirm your vault passphrase to change the AI provider.", 403)
        with g.db:
            providers.save(g.db, key, data)
        return providers.public(g.db, key)

    @app.get("/api/checkin.ics")
    def reminder():
        p = store.get(g.db, "profile")
        if not p.get("checkin_time"):
            raise Problem("Set a daily check-in time in Journal.", 409)
        local = datetime.now(ZoneInfo(p["timezone"]))
        start = datetime.combine(local.date(), datetime.strptime(p["checkin_time"], "%H:%M").time(), local.tzinfo)
        if start < local:
            start += timedelta(days=1)
        uid = hmac.digest(key, b"checkin-event", "sha256").hex()[:24]
        lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//OpenHealth//Journal//EN", "BEGIN:VEVENT",
                 f"UID:{uid}@openhealth.local", f"DTSTAMP:{datetime.now(UTC):%Y%m%dT%H%M%SZ}",
                 f"DTSTART;TZID={p['timezone']}:{start:%Y%m%dT%H%M%S}", "DURATION:PT5M", "RRULE:FREQ=DAILY",
                 "SUMMARY:OpenHealth check-in", "CLASS:PRIVATE", "BEGIN:VALARM", "TRIGGER:PT0M",
                 "ACTION:DISPLAY", "DESCRIPTION:Daily check-in", "END:VALARM", "END:VEVENT", "END:VCALENDAR", ""]
        return Response("\r\n".join(lines), mimetype="text/calendar",
                        headers={"Content-Disposition": "attachment; filename=openhealth-checkin.ics"})

    def dashboard(profile, entries, demo=False):
        days, items, duplicates = insights.summarize(entries, profile)
        today = model.today(profile)
        sources = {}
        for row in entries:
            if row["kind"] not in ("activity", "daily"):
                continue
            s = sources.setdefault(row["source"], {"first": row["day"], "latest": row["day"], "count": 0, "updated": row["updated"]})
            s.update(count=s["count"] + 1, first=min(s["first"], row["day"]), latest=max(s["latest"], row["day"]),
                     updated=max(s["updated"], row["updated"]))
        return {"profile": profile, "today": today, "days": days, "items": items,
                "lifestyle": insights.personal_days([], items),
                "movement": insights.movement_history(days, profile, today),
                "panel_drafts": insights.panel_drafts(items, profile),
                "duplicates": duplicates, "sources": sources, "demo": demo, "panel": model.PANEL,
                "capabilities": services.capabilities() | providers.public(g.db, key) if not demo else {}, "extras": coros.EXTRAS}

    @app.get("/api/sample")
    def example():
        tz = model.profile({"name": "Sample", "timezone": request.args.get("tz", "UTC")})["timezone"]
        p, entries = sample(model.today({"timezone": tz}))
        return dashboard(p | {"timezone": tz}, entries, True)

    @app.get("/api/state")
    def state():
        client = store.get(g.db, "coros_client", {})
        result = dashboard(store.get(g.db, "profile"), rows(g.db))
        poll = g.db.execute("SELECT * FROM runs WHERE source='COROS' ORDER BY id DESC LIMIT 1").fetchone()
        received = g.db.execute("SELECT max(ended) FROM runs WHERE source='COROS' AND added+changed+unchanged>0").fetchone()[0]
        return result | {"runs": history(g.db), "connected": bool(store.get(g.db, "coros")),
                         "poll": dict(poll) if poll else None, "received": received,
                         "history": store.get(g.db, "coros_history"),
                         "region": client.get("region", "us"), "syncing": sync_lock.locked(),
                         "file_count": g.db.execute("SELECT count(*) FROM files").fetchone()[0],
                         "notice": session.pop("notice", None)}

    @app.get("/api/entries/<uid>")
    def detail(uid):
        return store.item(store.find(g.db, uid))

    @app.get("/api/entries")
    def all_entries():
        conditions, args = filters()
        query = "SELECT * FROM entries WHERE " + conditions + " ORDER BY day DESC, rowid DESC LIMIT ? OFFSET ?"
        return jsonify([store.item(row) for row in g.db.execute(query, args)])

    @app.post("/api/entries")
    def add_record():
        data = payload()
        kind = data.get("kind")
        if kind == "race_result" and valid_day(data.get("day")) > model.today(store.get(g.db, "profile")):
            raise Problem("A finish time needs a completed race date.")
        if kind == "chat":
            raise Problem("Use the coach endpoint for conversations.")
        with g.db:
            uid, outcome = store.save(g.db, kind, data.get("day"), "Manual", data, merge=True)
            if kind == "activity" and data.get("scheduled_id"):
                planned = store.item(store.find(g.db, text(data["scheduled_id"], "Session ID")))
                if planned["kind"] != "scheduled" or planned["done"]:
                    raise Problem("That session has already been completed or removed.", 409)
                store.save(g.db, "scheduled", planned["day"], planned["source"],
                           planned | {"done": True}, replace_id=planned["id"])
        return {"id": uid, "outcome": outcome}

    @app.put("/api/entries/<uid>")
    def edit_record(uid):
        data = payload()
        with g.db:
            old = store.find(g.db, uid)
            if old["source"] not in ("Manual", "Planner") or old["kind"] == "chat":
                raise Problem("Imported records are read-only. Add a manual override or remove the record.", 409)
            item = store.item(old) | data
            if old["kind"] == "race_result" and valid_day(item["day"]) > model.today(store.get(g.db, "profile")):
                raise Problem("A finish time needs a completed race date.")
            if item.get("blocks") is None:
                item.pop("blocks", None)
            store.save(g.db, old["kind"], item["day"], old["source"], item, replace_id=uid)
        return {"id": uid}

    @app.delete("/api/entries/<uid>")
    def delete_record(uid):
        with g.db:
            old = store.find(g.db, uid)
            g.db.execute("DELETE FROM entries WHERE id=?", (uid,))
            if old["file"] and old["source"] == "Manual":
                g.db.execute("DELETE FROM files WHERE sha=? AND NOT EXISTS(SELECT 1 FROM entries WHERE file=?)",
                             (old["file"], old["file"]))
        return {"deleted": uid}

    @app.post("/api/document")
    def document():
        doc, form = upload(), request.form
        kind = form.get("kind")
        suffix = Path(doc.filename).suffix.lower()
        formats = {"memory": (".txt", ".md"), "record": (".txt", ".pdf", ".jpg", ".jpeg", ".png", ".json", ".xml")}
        if kind not in formats or suffix not in formats[kind]:
            raise Problem("Use TXT/Markdown for coach memory or PDF, text, images, XML or JSON for records.")
        note = form.get("note", "")
        if kind == "memory":
            try:
                note = doc.stream.read(32001).decode("utf-8-sig")
            except UnicodeDecodeError as exc:
                raise Problem("Memory must be a UTF-8 text file.") from exc
            if doc.stream.seek(0, 2) > 32000:
                raise Problem("Memory files are limited to 32,000 bytes.")
        with g.db:
            sha = store.archive(g.db, doc.filename, doc.stream, kind)
            uid, _ = store.save(g.db, kind, form.get("day"), "Manual",
                                {"title": form.get("title") or doc.filename, "note": note}, file=sha, external=sha)
        return {"id": uid}

    @app.post("/api/import")
    def import_file():
        file = upload()
        return ingest.import_file(g.db, file.filename, file.stream, request.form.get("csv_units"))

    @app.get("/api/files")
    def files():
        offset = integer(request.args.get("offset", 0), "Offset", 0, 10**9)
        return jsonify([dict(f) for f in g.db.execute("SELECT sha,name,category,size,created FROM files "
                                                      "ORDER BY rowid DESC LIMIT 50 OFFSET ?", (offset,))])

    @app.get("/api/files/<sha>")
    def original(sha):
        row = g.db.execute("SELECT rowid,name,size FROM files WHERE sha=?", (sha,)).fetchone()
        if not row:
            raise Problem("Original not found.", 404)

        def generate():
            with closing(store.connect(root)) as db, db.blobopen("files", "content", row["rowid"], readonly=True) as blob:
                while chunk := blob.read(MIB):
                    yield chunk
        return Response(generate(), mimetype="application/octet-stream",
                        headers={"Content-Disposition": f'attachment; filename="{row["name"]}"', "Content-Length": row["size"]})

    @app.delete("/api/files/<sha>")
    def remove_file(sha):
        with g.db:
            if not g.db.execute("DELETE FROM files WHERE sha=?", (sha,)).rowcount:
                raise Problem("Original not found.", 404)
        return {"deleted": sha}

    @app.get("/api/history")
    def sync_history():
        return jsonify(history(g.db, 50, integer(request.args.get("offset", 0), "Offset", 0, 10**9)))

    @app.get("/api/export/<fmt>")
    def export(fmt):
        if fmt == "zip":
            stream = portable.bundle(g.db)
        elif fmt == "csv":
            stream = io.BytesIO(portable.daily_csv(insights.summarize(rows(g.db), store.get(g.db, "profile"))[0]))
        elif fmt == "json":
            stream = io.BytesIO(store.encoded({"version": 1, "entries": rows(g.db, traces=True),
                                               "profile": store.get(g.db, "profile")}).encode())
        else:
            raise Problem("Unknown export format.", 404)
        return send_file(stream, as_attachment=True, download_name=f"openhealth-{date.today()}.{fmt}",
                         mimetype="application/octet-stream")

    @app.post("/api/erase")
    def erase():
        data = payload()
        if data.get("confirm") != "ERASE" or not check_password_hash(g.owner["hash"], str(data.get("password", ""))):
            raise Problem("Confirm the passphrase and enter ERASE.", 403)
        with exclusive(), g.db:
            revoked = coros.disconnect(g.db, key, online=services.capabilities()["online"])
            for table in ("entries", "runs", "files", "clients"):
                g.db.execute(f"DELETE FROM {table}")
            g.db.execute("DELETE FROM settings WHERE key='inference'")
            p = store.get(g.db, "profile")
            store.put(g.db, "profile", model.DEFAULTS | {"name": p["name"], "timezone": p["timezone"]})
        g.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        return {"erased": True, "revoked": revoked}

    @app.get("/api/clients")
    def clients():
        return jsonify([dict(row) for row in g.db.execute("SELECT id,name,scope,created,used FROM clients")])

    @app.post("/api/clients")
    def create_client():
        data = payload()
        if data.get("scope") not in ("read", "write", "both"):
            raise Problem("Choose a token scope.")
        raw = "oh_" + secrets.token_urlsafe(32)
        with g.db:
            try:
                g.db.execute("INSERT INTO clients VALUES(?,?,?,?,?,NULL)",
                             (secrets.token_hex(12), text(data.get("name"), "Name", 70), data["scope"], digest(raw), store.now()))
            except sqlite3.IntegrityError:
                raise Problem("App name already exists.", 409) from None
        return {"token": raw}, 201

    @app.delete("/api/clients/<uid>")
    def revoke(uid):
        with g.db:
            if not g.db.execute("DELETE FROM clients WHERE id=?", (uid,)).rowcount:
                raise Problem("Token not found.", 404)
        return {"revoked": uid}

    def filters():
        start, end = valid_day(request.args.get("from", "1900-01-01")), valid_day(request.args.get("to", "2200-12-31"))
        if start > end:
            raise Problem("The start date follows the end date.")
        conditions, args = "day BETWEEN ? AND ?", [start, end]
        if kind := request.args.get("kind"):
            conditions += " AND kind=?"
            args.append(kind)
        limit = integer(request.args.get("limit", 100), "Limit", 1, 1000)
        offset = integer(request.args.get("offset", 0), "Offset", 0, 10**9)
        return conditions, [*args, limit, offset]

    @app.get("/api/v1/entries")
    def read_api():
        conditions, args = filters()
        query = "SELECT * FROM entries WHERE kind IN ('daily','activity') AND " + conditions
        result = []
        for row in g.db.execute(query + " ORDER BY day,id LIMIT ? OFFSET ?", args):
            result.append({k: v for k, v in store.item(row).items() if k not in ("note", "file", "trace")})
        return jsonify(result)

    @app.get("/api/v1/days")
    def days_api():
        _, args = filters()
        days = insights.summarize(rows(g.db), store.get(g.db, "profile"))[0]
        return jsonify([d for d in days if args[0] <= d["day"] <= args[1]][args[-1]:args[-1] + args[-2]])

    @app.post("/api/v1/ingest")
    def write_api():
        data = payload()
        source = "App: " + g.client["name"]
        with store.tracked(g.db, source) as run:
            ingest.read_rows(run, data, source, api=True)
            if not sum(run.counts.values()):
                raise Problem("No data submitted.")
        return run.counts

    @app.post("/api/plan/<kind>")
    def plan(kind):
        data = payload()
        settings = store.get(g.db, "profile")
        if kind == "training":
            entries = insights.training_plan(data)
        elif kind == "meals":
            entries = services.meal_plan(data, settings)
        else:
            raise Problem("Unknown plan type.")
        if data.get("model", "template") != "template":
            if data.get("save") is not True:
                config = providers.selected(g.db, key, data["model"], data.get("consent"))
                start = (date.fromisoformat(model.today(settings)) - timedelta(days=27)).isoformat()
                days = insights.summarize(rows(g.db), settings)[0]
                recent = [d for d in days if start <= d["day"] <= model.today(settings)]
                entries = services.personalized_plan(kind, entries, data, settings, recent, config)
            else:
                # Persist the exact preview. A second model call could change what the owner approved.
                preview = data.get("preview")
                if not isinstance(preview, list) or len(preview) != len(entries):
                    raise Problem("Review the plan again before saving.")
                fields = ("title", "note", "blocks") if kind == "training" else ("title", "note", *model.NUTRITION)
                for row, approved in zip(entries, preview):
                    if not isinstance(approved, dict) or approved.get("day") != row["day"]:
                        raise Problem("Plan dates changed. Create a new preview.")
                    row.update({k: approved[k] for k in fields if k in approved})
        if data.get("save") is True:
            with g.db:
                for i in entries:
                    ident = f'{i["plan"]}:{i["day"]}:{i.get("slot", "")}'
                    if g.db.execute("SELECT 1 FROM entries WHERE source='Planner' AND external=?", (ident,)).fetchone():
                        raise Problem("A plan with those dates and goal already exists. Remove it or change the start.", 409)
                    store.save(g.db, i["kind"], i["day"], "Planner", i, external=ident)
        return jsonify(entries)

    @app.post("/api/plan/delete")
    def remove_plan():
        label = text(payload().get("plan"), "Plan")
        with g.db:
            result = g.db.execute("""DELETE FROM entries WHERE source='Planner' AND json_extract(body,'$.plan')=?
                                     AND (json_extract(body,'$.done')=0 OR json_extract(body,'$.planned')=1)""", (label,))
        return {"removed": result.rowcount}

    @app.post("/api/plan/schedule")
    def reschedule():
        data = payload()
        label = text(data.get("plan"), "Plan")
        pause = data.get("pause")
        if type(pause) is not bool:
            raise Problem("Choose pause or resume.")
        with g.db:
            g.db.execute("BEGIN IMMEDIATE")
            pending = [store.item(r) for r in g.db.execute(
                """SELECT * FROM entries WHERE kind='scheduled' AND source='Planner'
                   AND json_extract(body,'$.plan')=? AND json_extract(body,'$.done')=0 ORDER BY day""", (label,))]
            if not pending:
                raise Problem("No unfinished workouts in this plan.", 409)
            offset = timedelta()
            if not pause:
                offset = date.fromisoformat(valid_day(data.get("start"))) - date.fromisoformat(pending[0]["day"])
            for row in pending:
                day = (date.fromisoformat(row["day"]) + offset).isoformat()
                store.save(g.db, "scheduled", day, "Planner", row | {"paused": pause}, replace_id=row["id"])
        return {"updated": len(pending)}

    @app.post("/api/ask")
    def ask():
        data = payload()
        p = store.get(g.db, "profile")
        days, items, _ = insights.summarize(rows(g.db), p)
        start, end = valid_day(data.get("from") or "1900-01-01"), valid_day(data.get("to") or model.today(p))
        if end < start:
            raise Problem("Invalid date range.")
        days = [d for d in insights.personal_days(days, items) if start <= d["day"] <= end]
        items = [i for i in items if i["kind"] in ("memory", "chat") or start <= i["day"] <= end]
        mode = data.get("mode", "local")
        config = None if mode == "local" else providers.selected(g.db, key, mode, data.get("consent"))
        reply = services.coach(data.get("question"), mode, days, items, p, data.get("memory") is True, config)
        with g.db:
            store.save(g.db, "chat", model.today(p), "Manual", {"question": data["question"], "answer": reply, "mode": mode})
        return {"answer": reply}

    @app.post("/api/weather")
    def weather():
        return services.weather(payload().get("city"))

    @app.post("/api/research")
    def research():
        return jsonify(services.research(payload().get("query")))

    @app.post("/api/food")
    def food():
        config = providers.selected(g.db, key, request.form.get("provider", "ollama"), request.form.get("consent") == "on")
        return services.ai_food(request.form.get("description", ""), request.files.get("file"), config)

    @app.post("/api/transcribe")
    def voice():
        return {"text": services.transcribe(upload())}

    @contextmanager
    def exclusive():
        if not sync_lock.acquire(blocking=False):
            raise Problem("A sync is already in progress.", 409)
        try:
            yield
        finally:
            sync_lock.release()

    def start_sync(start=None, end=None):
        """Poll start..end in the background; without dates, import the next older month of history."""
        services.require_online()
        if not sync_lock.acquire(blocking=False):
            raise Problem("A sync is already in progress.", 409)

        def work():
            try:
                with closing(store.connect(root)) as db:
                    if store.get(db, "coros"):
                        span = (start, end) if start else coros.history_step(db, key)
                        if start:
                            coros.poll(db, key, start, end)
                        if span and store.get(db, "profile").get("auto_fit"):
                            coros.fetch_missing_files(db, key, *span)
            except Problem as exc:
                app.logger.warning("COROS sync: %s", exc)
            except Exception:
                app.logger.exception("COROS sync failed")
            finally:
                sync_lock.release()
        threading.Thread(target=work, daemon=True, name="coros-sync").start()

    @app.post("/api/coros/authorize")
    def authorize():
        services.require_online()
        with exclusive(), g.db:
            if store.get(g.db, "coros"):
                raise Problem("Disconnect the existing COROS account first.", 409)
            url = coros.authorize(g.db, key, payload().get("region"), f"{urlsplit(origin).scheme}://{request.host}", session["sid"])
        return {"url": url}

    @app.get("/coros/callback")
    def callback():
        try:
            services.require_online()
            with exclusive(), g.db:
                coros.exchange(g.db, key, request.args, session["sid"])
                end = model.today(store.get(g.db, "profile"))
                start = (date.fromisoformat(end) - timedelta(days=13)).isoformat()
                coros.start_history(g.db, start)
            start_sync(start, end)
            session["notice"] = "COROS authorized. Importing the past 14 days, then older history in the background."
        except Problem as exc:
            session["notice"] = str(exc)
        return redirect("/#sources")

    @app.post("/api/coros/disconnect")
    def disconnect():
        with exclusive(), g.db:
            return {"revoked": coros.disconnect(g.db, key, online=services.capabilities()["online"])}

    @app.post("/api/coros/sync")
    def sync():
        if not store.get(g.db, "coros"):
            raise Problem("Connect COROS first.", 409)
        data = payload()
        today = model.today(store.get(g.db, "profile"))
        end = valid_day(data.get("end") or today)
        if end > today:
            raise Problem("End date cannot be in the future.")
        count = integer(data.get("days", 2), "Days", 1, 31)
        start_sync((date.fromisoformat(end) - timedelta(days=count - 1)).isoformat(), end)
        return {"scheduled": True}, 202

    @app.get("/api/activities/<uid>/coros")
    def activity_coros(uid):
        a = coros.coros_entry(g.db, uid)
        if not a:
            return {"available": False}
        refresh = request.args.get("refresh") == "1"
        cached = store.get(g.db, f"coros_activity:{a['external']}")
        if cached and not refresh:
            return {"available": True, **cached}
        if not store.get(g.db, "coros"):
            return {"available": False}
        services.require_online()
        with waiting():
            return {"available": True, **coros.activity_detail(g.db, key, a, refresh)}

    @app.post("/api/activities/<uid>/fit")
    def activity_fit(uid):
        a = coros.coros_entry(g.db, uid)
        if not a:
            raise Problem("This activity did not come from COROS.", 404)
        if not store.get(g.db, "coros"):
            raise Problem("Connect COROS first.", 409)
        services.require_online()
        with waiting():
            run_file = coros.activity_fit(g.db, key, a)
        run = g.db.execute("SELECT status, added, changed, unchanged, detail FROM runs WHERE file=? ORDER BY id DESC",
                           (run_file,)).fetchone() if run_file else None
        return {"file": run_file, "run": dict(run) if run else None}

    @contextmanager
    def waiting():
        # Detail requests are short; wait briefly for a background sync instead of failing at once.
        if not sync_lock.acquire(timeout=45):
            raise Problem("COROS is busy syncing. Try again in a minute.", 409)
        try:
            yield
        finally:
            sync_lock.release()

    @app.post("/api/coros/extra")
    def extra():
        services.require_online()
        data = payload()
        with exclusive():
            return {"file": coros.extra(g.db, key, data.get("tool"), data.get("arguments", {}))}

    def auto_sync():
        if sync_lock.locked() or not services.capabilities()["online"]:
            return
        with closing(store.connect(root)) as db:
            p = store.get(db, "profile")
            if not p["sync_minutes"] or not store.get(db, "coros"):
                return
            if store.get(db, "coros_history") is None:  # connected before history import existed
                oldest = db.execute("SELECT min(day) FROM entries WHERE source='COROS'").fetchone()[0]
                with db:
                    coros.start_history(db, oldest or model.today(p))
            last = db.execute("SELECT max(started) FROM runs WHERE source='COROS'").fetchone()[0]
            if last and datetime.now(UTC) - datetime.fromisoformat(last) < timedelta(minutes=p["sync_minutes"]):
                if coros.history_due(db):
                    start_sync()
                return
            zone = ZoneInfo(p["timezone"])
            end = datetime.now(zone).date()
            first = end - timedelta(days=1)
            previous = db.execute("SELECT max(ended) FROM runs WHERE source='COROS' AND added+changed+unchanged>0").fetchone()[0]
            if previous:
                last_received = datetime.fromisoformat(previous).astimezone(zone).date()
                first = max(end - timedelta(days=30), min(first, last_received))
            start_sync(first.isoformat(), end.isoformat())

    app.extensions["auto_sync"] = auto_sync
    return app
