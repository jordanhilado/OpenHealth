import base64
import hmac
import io
import json
import os
import re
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

import segno
from flask import Flask, Response, g, jsonify, redirect, request, send_file, session
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

from . import backups, coach, connectors, coros, ingest, insights, model, overview, portable, providers, services, store
from .model import Problem, integer, text, valid_day
from .sample import sample
from .store import digest, rows

__version__ = "0.1.0"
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


def history(db, limit=12, offset=0):
    return [dict(r) for r in db.execute("SELECT * FROM runs ORDER BY id DESC LIMIT ? OFFSET ?", (limit, offset))]


def credentials(value):
    return {"hash": generate_password_hash(password(value)), "version": secrets.token_hex(16)}


def issue_recovery_key(owner):
    raw = base64.b32encode(secrets.token_bytes(20)).decode("ascii")
    owner["recovery"] = digest(raw)
    return "-".join(raw[i:i + 4] for i in range(0, len(raw), 4))


def server_origin():
    if status := os.environ.get("OPENHEALTH_TAILSCALE_SERVE"):
        config = json.loads(Path(status).read_text(encoding="utf-8"))
        web = config.get("Web") if isinstance(config, dict) else None
        funnel = config.get("AllowFunnel", {}) if isinstance(config, dict) else {}
        if not isinstance(web, dict) or len(web) != 1 or not isinstance(funnel, dict) or any(funnel.values()):
            raise RuntimeError("Expected a single private Tailscale Serve site without Funnel.")
        host = next(iter(web))
        if not re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+\.ts\.net:443", host):
            raise RuntimeError("Enable MagicDNS and HTTPS for the Tailscale Serve site.")
        return "https://" + host.removesuffix(":443")
    port = os.environ.get("OPENHEALTH_PORT", "8787")
    return os.environ.get("OPENHEALTH_ORIGIN", f"http://127.0.0.1:{port}")



def create_app(folder=None, origin=None):
    app = Flask(__name__)
    root = Path(folder).resolve() if folder is not None else store.data_directory()
    backup_dir = backups.directory(root)
    origin = (origin or server_origin()).rstrip("/")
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
                code = os.environ.get("OPENHEALTH_SETUP_CODE", secrets.token_urlsafe(20))
                if not 24 <= len(code) <= 256 or not code.isascii() or not code.isprintable() or " " in code:
                    raise RuntimeError("OPENHEALTH_SETUP_CODE must be 24 to 256 random ASCII characters without spaces.")
                with os.fdopen(os.open(setup_code, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as f:
                    f.write(code)
    app.config.update(SECRET_KEY=hmac.digest(key, b"openhealth-cookie", "sha256"), MAX_CONTENT_LENGTH=512 * MIB,
                      SESSION_COOKIE_NAME="openhealth", SESSION_COOKIE_HTTPONLY=True,
                      SESSION_COOKIE_SECURE=url.scheme == "https", SESSION_COOKIE_SAMESITE="Lax",
                      PERMANENT_SESSION_LIFETIME=timedelta(days=7), SESSION_REFRESH_EACH_REQUEST=False,
                      DATA=root, ORIGIN=origin)
    app.json.sort_keys = False
    failed = deque(maxlen=10)
    sync_locks = {c.id: threading.Lock() for c in connectors.all()}
    backup_lock = threading.Lock()
    login_lock = threading.Lock()

    @app.before_request
    def guard():
        if f"{url.scheme}://{request.host}" not in origins:
            app.logger.warning("Rejected Host %r; OPENHEALTH_ORIGIN is %s. Preserve Host at the proxy.",
                               request.host[:255], origin)
            raise Problem("Host does not match OPENHEALTH_ORIGIN. Open the address in the server log "
                          "or configure your HTTPS proxy to preserve the Host header.", 400)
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
        if not g.authed and request.endpoint not in ("status", "setup", "login", "recover", "example"):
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

    @app.get("/api/phone")
    def phone():
        if loopback:
            return {"url": None, "qr": None}
        link = origin + ("/#sources/shortcut" if request.args.get("shortcut") == "1" else "/")
        return {"url": link, "qr": segno.make_qr(link).png_data_uri(scale=6)}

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
            if require_code:
                expected = setup_code.read_text().strip() if setup_code.is_file() else ""
                supplied = data.get("code")
                if not expected or not isinstance(supplied, str) or not hmac.compare_digest(
                        digest(expected), digest(supplied.strip())):
                    raise Problem("Enter the one-time code from the server or hosting dashboard.", 403)
            owner = credentials(data.get("password"))
            recovery_key = issue_recovery_key(owner)
            store.put(g.db, "owner", owner)
            store.put(g.db, "profile", settings)
        setup_code.unlink(missing_ok=True)
        return unlock(owner["version"]) | {"recovery_key": recovery_key}

    def check_attempts():
        if len(failed) == failed.maxlen and failed[0] > time.monotonic() - 60:
            raise Problem("Too many attempts. Try again in a minute.", 429)

    def verify_password(value, *, signing_in=False):
        check_attempts()
        owner = store.get(g.db, "owner")
        if not signing_in and (not owner or session.get("version") != owner["version"]):
            raise Problem("Unlock your vault first.", 401)
        if not owner or not isinstance(value, str) or len(value) > 256 or not check_password_hash(owner["hash"], value):
            failed.append(time.monotonic())
            raise Problem("Incorrect passphrase.", 401 if signing_in else 403)
        failed.clear()
        return owner

    @app.post("/api/login")
    def login():
        data = payload()
        with login_lock:
            owner = verify_password(data.get("password"), signing_in=True)
        return unlock(owner["version"])

    @app.post("/api/recovery-key")
    def replace_recovery_key():
        data = payload()
        with login_lock, g.db:
            owner = verify_password(data.get("current"))
            recovery_key = issue_recovery_key(owner)
            store.put(g.db, "owner", owner)
        return {"recovery_key": recovery_key}

    @app.post("/api/recover")
    def recover():
        data = payload()
        supplied = data.get("recovery_key")
        raw = supplied.strip().replace("-", "").upper() if isinstance(supplied, str) and len(supplied) <= 100 else ""
        with login_lock, g.db:
            check_attempts()
            # Read inside the transaction so two requests cannot spend the same key.
            g.db.execute("BEGIN IMMEDIATE")
            saved = store.get(g.db, "owner", {}).get("recovery", "")
            if not saved or not hmac.compare_digest(saved, digest(raw)):
                failed.append(time.monotonic())
                raise Problem("Invalid or already used recovery key.", 403)
            owner = credentials(data.get("password"))
            recovery_key = issue_recovery_key(owner)
            store.put(g.db, "owner", owner)
            failed.clear()
        return unlock(owner["version"]) | {"recovery_key": recovery_key}

    @app.post("/api/logout")
    def logout():
        session.clear()
        return {"unlocked": False}

    @app.post("/api/password")
    def change_password():
        data = payload()
        with login_lock, g.db:
            owner = verify_password(data.get("current")) | credentials(data.get("password"))
            store.put(g.db, "owner", owner)
        return unlock(owner["version"])

    @app.post("/api/profile")
    def settings():
        data = payload()
        with g.db:
            g.db.execute("BEGIN IMMEDIATE")
            profile = model.profile(store.get(g.db, "profile") | data)
            if "overview_auto" in data:
                overview.set_automatic(g.db, key, data)
            store.put(g.db, "profile", profile)
        return profile

    @app.post("/api/inference")
    def configure_inference():
        data = payload()
        if not check_password_hash(g.owner["hash"], str(data.get("password", ""))):
            raise Problem("Confirm your vault passphrase to change the AI provider.", 403)
        with g.db:
            providers.save(g.db, key, data)
            overview.clear(g.db)
        return providers.public(g.db, key)

    @app.post("/api/coach/overview")
    def generate_overview():
        return overview.generate(g.db, key, payload())

    def dashboard(profile, entries, demo=False):
        capabilities = services.capabilities() | providers.public(g.db, key) if not demo else {}
        days, items, duplicates = insights.summarize([i for i in entries if i["kind"] not in ("chat", "memory")], profile)
        today = model.today(profile)
        sources = {}
        source_rows = []
        for row in entries:
            if row["kind"] not in ("activity", "daily"):
                continue
            s = sources.setdefault(row["source"], {"first": row["day"], "latest": row["day"], "count": 0, "updated": row["updated"]})
            s.update(count=s["count"] + 1, first=min(s["first"], row["day"]), latest=max(s["latest"], row["day"]),
                     updated=max(s["updated"], row["updated"]))
            source_rows.append({k: row[k] for k in ("id", "kind", "source", "day", "time", "title", "sport") if k in row})
        conn_list = [
            {"id": c.id, "name": c.name, "source": c.source, "auth_type": c.auth_type, "description": c.description,
             "experimental": c.experimental,
             "connected": False, "syncing": False, "poll": None, "received": None, "history": None,
             "capabilities": dict(c.capabilities), "config": {}}
            for c in connectors.all()
        ] if demo else [c.status(g.db, syncing=sync_locks[c.id].locked()) for c in connectors.all()]
        connected = {c["source"]: c["connected"] for c in conn_list}
        return {"profile": profile, "today": today, "days": days, "items": items,
                "coach": coach.workspace(entries, profile, connected), "connected": any(connected.values()),
                "source_rows": source_rows,
                "lifestyle": insights.personal_days([], items),
                "movement": insights.movement_history(days, profile, today),
                "panel_drafts": insights.panel_drafts(items, profile),
                "duplicates": duplicates, "sources": sources, "demo": demo, "panel": model.PANEL, "palettes": model.PALETTES,
                "connectors": conn_list, "overview": overview.status(g.db, profile, capabilities),
                "capabilities": capabilities, "extras": coros.EXTRAS}

    @app.get("/api/sample")
    def example():
        tz = model.profile({"name": "Sample", "timezone": request.args.get("tz", "UTC")})["timezone"]
        p, entries = sample(model.today({"timezone": tz}))
        return dashboard(p | {"timezone": tz}, entries, True)

    @app.get("/api/state")
    def state():
        result = dashboard(store.get(g.db, "profile"), rows(g.db))
        conn_list = result["connectors"]
        coros_state = next(c for c in conn_list if c["id"] == "coros")
        active_polls = [c["poll"] for c in conn_list if c["poll"]]
        latest_poll = max(active_polls, key=lambda r: r["id"]) if active_polls else None
        active_received = [c["received"] for c in conn_list if c["received"]]
        return result | {"runs": history(g.db),
                         "coros_connected": coros_state["connected"],
                         "has_recovery_key": bool(g.owner.get("recovery")), "backups": backups.status(g.db, backup_dir),
                         "poll": coros_state["poll"] if coros_state["connected"] else latest_poll,
                         "received": coros_state["received"] if coros_state["connected"] else (max(active_received) if active_received else None),
                         "history": coros_state["history"],
                         "region": coros_state["config"].get("region", "us"),
                         "syncing": any(c["syncing"] for c in conn_list),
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
        if kind in ("chat", "memory"):
            raise Problem("Use Coach to manage conversations and memory.md.")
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
            if old["source"] not in ("Manual", "Planner") or old["kind"] in ("chat", "memory"):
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
            if old["kind"] in ("chat", "memory"):
                raise Problem("Use Coach to manage conversations and memory.md.", 409)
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
        if kind != "record" or suffix not in (".txt", ".pdf", ".jpg", ".jpeg", ".png", ".json", ".xml"):
            raise Problem("Use PDF, text, images, XML or JSON for records.")
        note = form.get("note", "")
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

    @app.post("/api/backups")
    def configure_backups():
        data = payload()
        if not isinstance(data.get("enabled"), bool):
            raise Problem("Choose whether to enable automatic backups.")
        with exclusive(backup_lock), login_lock, g.db:
            verify_password(data.get("current"))
            phrase = password(data.get("phrase")) if data["enabled"] else None
            if phrase == data.get("current"):
                raise Problem("Use a separate backup passphrase, not your vault passphrase.")
            backups.configure(g.db, key, phrase)
        return backups.status(g.db, backup_dir)

    @app.get("/api/backups/latest")
    def latest_backup():
        path = backups.latest(g.db, backup_dir)
        try:
            return send_file(path, as_attachment=True, mimetype="application/octet-stream", conditional=False)
        except FileNotFoundError:
            raise Problem("Backup file not found. Check the server backup folder.", 404) from None

    @app.post("/api/backups/restore")
    def restore_backup():
        file = upload()
        if file.stream.seek(0, 2) > 500 * MIB:
            raise Problem("For backups over 500 MiB use the restore command.", 413)
        file.stream.seek(0)
        with exclusive(), exclusive(backup_lock):
            with login_lock:
                verify_password(request.form.get("current"))
            count = backups.restore(g.db, file.stream, password(request.form.get("phrase")))
        return {"restored": count}

    @app.post("/api/erase")
    def erase():
        data = payload()
        if data.get("confirm") != "ERASE" or not check_password_hash(g.owner["hash"], str(data.get("password", ""))):
            raise Problem("Confirm the passphrase and enter ERASE.", 403)
        with exclusive(), exclusive(backup_lock), g.db:
            online = services.capabilities()["online"]
            revoked = all(c.disconnect(g.db, key, online=online) for c in connectors.all())
            g.db.execute("DELETE FROM settings WHERE key LIKE 'conn:%'")
            for table in ("entries", "runs", "files", "clients"):
                g.db.execute(f"DELETE FROM {table}")
            g.db.execute("DELETE FROM settings WHERE key IN ('inference','backups')")
            overview.clear(g.db)
            store.put(g.db, "coach_epoch", secrets.token_hex(12))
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

    def watch_bridge():
        # Reading the watch for this vault takes both permissions: it is told where to read and writes what it finds.
        if g.client["scope"] != "both":
            raise Problem("Use a personal app token with read and write permission.", 403)
        c = connectors.get("coroswatch")
        if not c.connected(g.db):
            raise Problem("Connect COROS Watch in Data sources first.", 409)
        return c

    @app.get("/api/v1/watch")
    def watch_begin():
        return watch_bridge().begin(g.db, key)

    @app.post("/api/v1/watch/sign")
    def watch_sign():
        c, data = watch_bridge(), payload()
        try:
            base, challenge = bytes.fromhex(data["base"]), bytes.fromhex(data["challenge"])
        except (KeyError, TypeError, ValueError):
            raise Problem("Expected the sign-in messages as hex.") from None
        return {"signed": c.sign(g.db, key, base, challenge)}

    @app.post("/api/v1/watch")
    def watch_receive():
        from .corosble import sync as watch_sync
        c, sent = watch_bridge(), payload()
        data, label = watch_sync.unpack(sent), sent.get("watch")
        if abs(data["read"] - time.time()) > 86400:
            raise Problem("The read's time is more than a day from this server's. Check both clocks.")
        with exclusive(c.id):
            run = c.receive(g.db, key, data, label if isinstance(label, str) else None)
            return dict(g.db.execute("SELECT status, added, changed, unchanged, detail FROM runs WHERE id=?", (run,)).fetchone())

    @app.post("/api/v1/ingest")
    def write_api():
        data = payload()
        source = "App: " + g.client["name"]
        with store.tracked(g.db, source) as run:
            ingest.read_rows(run, data, source, api=True)
            if not sum(run.counts.values()):
                raise Problem("No data submitted.")
        return run.counts

    @app.post("/api/plan/training")
    def plan():
        data = payload()
        settings = store.get(g.db, "profile")
        entries = insights.training_plan(data)
        if data.get("model", "template") != "template":
            if data.get("save") is not True:
                config = providers.selected(g.db, key, data["model"], data.get("consent"))
                start = (date.fromisoformat(model.today(settings)) - timedelta(days=27)).isoformat()
                days = insights.summarize(rows(g.db), settings)[0]
                recent = [d for d in days if start <= d["day"] <= model.today(settings)]
                entries = services.personalized_plan(entries, data, settings, recent, config)
            else:
                # Persist the exact preview. A second model call could change what the owner approved.
                preview = data.get("preview")
                if not isinstance(preview, list) or len(preview) != len(entries):
                    raise Problem("Review the plan again before saving.")
                for row, approved in zip(entries, preview):
                    if not isinstance(approved, dict) or approved.get("day") != row["day"]:
                        raise Problem("Plan dates changed. Create a new preview.")
                    row.update({k: approved[k] for k in ("title", "note", "blocks") if k in approved})
        if data.get("save") is True:
            with g.db:
                for i in entries:
                    ident = f'{i["plan"]}:{i["day"]}:'
                    if g.db.execute("SELECT 1 FROM entries WHERE source='Planner' AND external=?", (ident,)).fetchone():
                        raise Problem("A plan with those dates and goal already exists. Remove it or change the start.", 409)
                    store.save(g.db, i["kind"], i["day"], "Planner", i, external=ident)
        return jsonify(entries)

    @app.post("/api/plan/delete")
    def remove_plan():
        label = text(payload().get("plan"), "Plan")
        with g.db:
            result = g.db.execute("""DELETE FROM entries WHERE source='Planner' AND json_extract(body,'$.plan')=?
                                     AND json_extract(body,'$.done')=0""", (label,))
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

    @app.get("/api/coach")
    def coach_workspace():
        return coach.workspace(rows(g.db), store.get(g.db, "profile"), coach.device_status(g.db))

    @app.get("/api/coach/memory.md")
    def download_memory():
        doc = coach.memory(rows(g.db), store.get(g.db, "profile"), coach.device_status(g.db))
        return Response(doc["markdown"], mimetype="text/markdown",
                        headers={"Content-Disposition": 'attachment; filename="memory.md"'})

    @app.put("/api/coach/memory")
    def edit_memory():
        coach.edit_memory(g.db, payload())
        return coach_workspace()["memory"]

    @app.put("/api/coach/conversations/<uid>")
    def edit_conversation(uid):
        coach.edit_conversation(g.db, uid, payload())
        return {"id": uid}

    @app.delete("/api/coach/conversations/<uid>")
    def delete_conversation(uid):
        coach.delete_conversation(g.db, uid)
        return {"deleted": uid}

    @app.post("/api/ask")
    def ask():
        return coach.ask(g.db, key, payload())

    @app.post("/api/transcribe")
    def voice():
        return {"text": services.transcribe(upload())}

    @contextmanager
    def exclusive(target=None):
        if target is backup_lock:
            if not backup_lock.acquire(blocking=False):
                raise Problem("A backup is already in progress.", 409)
            try:
                yield
            finally:
                backup_lock.release()
            return
        locks = [sync_locks[target]] if target else [sync_locks[c.id] for c in connectors.all()]
        acquired = []
        try:
            for lock in locks:
                if not lock.acquire(blocking=False):
                    raise Problem("A sync is already in progress.", 409)
                acquired.append(lock)
            yield
        finally:
            for lock in reversed(acquired):
                lock.release()

    def start_sync(cid, start=None, end=None, background=False):
        """Poll start..end in the background; without dates, import the next older month of history."""
        c = connectors.get(cid)
        if not c.local:
            services.require_online()
        lock = sync_locks[c.id]
        if not lock.acquire(blocking=False):
            raise Problem(f"{c.name} is already syncing.", 409)

        def work():
            try:
                with closing(store.connect(root)) as db:
                    if c.connected(db):
                        span = (start, end) if start else c.history_step(db, key)
                        if start:
                            c.poll(db, key, start, end, **({"background": True} if background and c.local else {}))
                        if span and store.get(db, "profile").get("auto_fit"):
                            c.fetch_missing_files(db, key, *span)
            except Problem as exc:
                app.logger.warning("%s sync: %s", c.name, exc)
            except Exception:
                app.logger.exception("%s sync failed", c.name)
            finally:
                lock.release()
        threading.Thread(target=work, daemon=True, name=f"{c.id}-sync").start()

    def authorize_connector(cid):
        c = connectors.get(cid)
        services.require_online()
        with exclusive(c.id), g.db:
            if c.connected(g.db):
                raise Problem(f"Disconnect the existing {c.name} account first.", 409)
            auth_url = c.authorize(g.db, key, payload(), f"{urlsplit(origin).scheme}://{request.host}", session["sid"])
        return {"url": auth_url}

    def callback_connector(cid):
        c = connectors.get(cid)
        try:
            services.require_online()
            with exclusive(c.id), g.db:
                c.exchange(g.db, key, request.args, session["sid"])
                end = model.today(store.get(g.db, "profile"))
                start = (date.fromisoformat(end) - timedelta(days=13)).isoformat()
                if c.capabilities.get("history_backfill"):
                    c.start_history(g.db, start)
            start_sync(c.id, start, end)
            session["notice"] = f"{c.name} authorized. Importing the past 14 days, then older history in the background."
        except Problem as exc:
            session["notice"] = str(exc)
        return redirect("/#sources")

    def connect_connector(cid):
        c = connectors.get(cid)
        services.require_online()
        with exclusive(c.id), g.db:
            if c.connected(g.db):
                raise Problem(f"Disconnect the existing {c.name} account first.", 409)
            c.connect(g.db, key, payload())
            end = model.today(store.get(g.db, "profile"))
            start = (date.fromisoformat(end) - timedelta(days=13)).isoformat()
            if c.capabilities.get("history_backfill"):
                c.start_history(g.db, start)
        if c.can_sync():
            start_sync(c.id, start, end)
        return {"connected": True, "scheduled": c.can_sync()}

    def disconnect_connector(cid):
        c = connectors.get(cid)
        with exclusive(c.id), g.db:
            return {"revoked": c.disconnect(g.db, key, online=services.capabilities()["online"])}

    def sync_connector(cid, data):
        c = connectors.get(cid)
        if not c.connected(g.db):
            raise Problem(f"Connect {c.name} first.", 409)
        today_str = model.today(store.get(g.db, "profile"))
        end = valid_day(data.get("end") or today_str)
        if end > today_str:
            raise Problem("End date cannot be in the future.")
        count = integer(data.get("days", 2), "Days", 1, c.max_window_days)
        start_sync(c.id, (date.fromisoformat(end) - timedelta(days=count - 1)).isoformat(), end)
        return {"scheduled": True}, 202

    @app.post("/api/connectors/<cid>/authorize")
    def connector_authorize(cid):
        return authorize_connector(cid)

    @app.get("/connectors/<cid>/callback")
    def connector_callback(cid):
        return callback_connector(cid)

    @app.post("/api/connectors/<cid>/connect")
    def connector_connect(cid):
        return connect_connector(cid)

    @app.post("/api/connectors/<cid>/disconnect")
    def connector_disconnect(cid):
        return disconnect_connector(cid)

    @app.post("/api/connectors/<cid>/sync")
    def connector_sync(cid):
        return sync_connector(cid, payload())

    @app.post("/api/connectors/sync")
    def sync_all_connectors():
        active = connectors.connected(g.db)
        if not active:
            raise Problem("Connect a device first.", 409)
        active = [c for c in active if c.can_sync()]
        if not active:
            raise Problem("This server has no Bluetooth to reach your watch. Run 'openhealth watch' on a computer near it.", 409)
        data = payload()
        scheduled = []
        for c in active:
            try:
                sync_connector(c.id, data)
                scheduled.append(c.id)
            except Problem as exc:
                if exc.status != 409:
                    raise
        if not scheduled:
            raise Problem("All connected devices are already syncing.", 409)
        return {"scheduled": scheduled}, 202

    @app.post("/api/connectors/<cid>/extra")
    def connector_extra(cid):
        c = connectors.get(cid)
        services.require_online()
        data = payload()
        with exclusive(c.id):
            return {"file": c.extra(g.db, key, data.get("tool"), data.get("arguments", {}))}

    @app.post("/api/coros/authorize")
    def authorize():
        return authorize_connector("coros")

    @app.get("/coros/callback")
    def callback():
        return callback_connector("coros")

    @app.post("/api/coros/disconnect")
    def disconnect():
        return disconnect_connector("coros")

    @app.post("/api/coros/sync")
    def sync():
        return sync_connector("coros", payload())

    @app.post("/api/coros/extra")
    def extra():
        return connector_extra("coros")

    @contextmanager
    def waiting(cid):
        # Detail requests are short; wait briefly for a background sync instead of failing at once.
        c = connectors.get(cid)
        if not sync_locks[c.id].acquire(timeout=45):
            raise Problem(f"{c.name} is busy syncing. Try again in a minute.", 409)
        try:
            yield
        finally:
            sync_locks[c.id].release()

    def load_activity_detail(uid, forced_cid=None):
        if forced_cid:
            c = connectors.get(forced_cid)
            a = c.entry_for(g.db, uid)
        else:
            c, a = connectors.for_activity(g.db, uid)
        if not c or not a:
            return {"available": False}
        refresh = request.args.get("refresh") == "1"
        cached = getattr(c, "cached_detail", lambda *_: None)(g.db, a)
        if cached and not refresh:
            return cached
        if not c.connected(g.db):
            return {"available": False}
        services.require_online()
        with waiting(c.id):
            return c.activity_detail(g.db, key, a, refresh)

    @app.get("/api/activities/<uid>/detail")
    def activity_detail(uid):
        return load_activity_detail(uid)

    @app.get("/api/activities/<uid>/coros")
    def activity_coros(uid):
        return load_activity_detail(uid, forced_cid="coros")

    @app.post("/api/activities/<uid>/fit")
    def activity_fit(uid):
        c, a = connectors.for_activity(g.db, uid)
        if not c or not a or not c.capabilities.get("fit_download"):
            raise Problem("This activity does not have an available provider FIT download.", 404)
        if not c.connected(g.db):
            raise Problem(f"Connect {c.name} first.", 409)
        services.require_online()
        with waiting(c.id):
            run_file = c.activity_fit(g.db, key, a)
        run = g.db.execute("SELECT status, added, changed, unchanged, detail FROM runs WHERE file=? ORDER BY id DESC",
                           (run_file,)).fetchone() if run_file else None
        return {"file": run_file, "run": dict(run) if run else None}

    def auto_sync():
        online = services.capabilities()["online"]
        with closing(store.connect(root)) as db:
            p = store.get(db, "profile")
            if not p["sync_minutes"]:
                return
            zone = ZoneInfo(p["timezone"])
            end = datetime.now(zone).date()
            for c in connectors.connected(db):
                if sync_locks[c.id].locked() or not (online or c.local) or not c.can_sync():
                    continue
                if c.capabilities.get("history_backfill") and c.history_state(db) is None:
                    oldest = db.execute("SELECT min(day) FROM entries WHERE source=?", (c.source,)).fetchone()[0]
                    with db:
                        c.start_history(db, oldest or model.today(p))
                last = db.execute("SELECT max(started) FROM runs WHERE source=?", (c.source,)).fetchone()[0]
                if last and datetime.now(UTC) - datetime.fromisoformat(last) < timedelta(minutes=p["sync_minutes"]):
                    if c.history_due(db):
                        start_sync(c.id)
                    continue
                first = end - timedelta(days=1)
                previous = db.execute(
                    "SELECT max(ended) FROM runs WHERE source=? AND added+changed+unchanged>0", (c.source,)
                ).fetchone()[0]
                if previous:
                    last_received = datetime.fromisoformat(previous).astimezone(zone).date()
                    first = max(end - timedelta(days=c.max_window_days - 1), min(first, last_received))
                start_sync(c.id, first.isoformat(), end.isoformat(), background=True)

    def auto_backup():
        with backup_lock, closing(store.connect(root)) as db:
            backups.run_due(db, key, backup_dir)

    app.extensions["auto_backup"] = auto_backup
    app.extensions["auto_sync"] = auto_sync
    return app
