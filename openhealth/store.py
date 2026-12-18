import hashlib
import json
import os
import secrets
import shutil
import sqlite3
import sys
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path

from cryptography.fernet import Fernet
from platformdirs import user_data_path
from werkzeug.utils import secure_filename

from .model import DEFAULTS, Problem, clean, text, valid_day


def now():
    return datetime.now(UTC).isoformat(timespec="seconds")


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def encoded(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def data_directory():
    if configured := os.environ.get("OPENHEALTH_DATA"):
        return Path(configured).expanduser().resolve()
    name = "OpenHealth" if sys.platform in ("win32", "darwin") else "openhealth"
    default = user_data_path(name, appauthor=False).resolve()
    legacy = (Path.cwd() / "data").resolve()
    if legacy != default and (legacy / "openhealth.sqlite3").is_file():
        if (default / "openhealth.sqlite3").is_file():
            raise RuntimeError(f"Two vaults found. Set OPENHEALTH_DATA to {legacy} or {default}.")
        return legacy
    return default


def connect(folder):
    db = sqlite3.connect(Path(folder) / "openhealth.sqlite3", timeout=20)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA secure_delete=ON")
    return db


def initialize(folder):
    folder = Path(folder)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    key = folder / "vault.key"
    if not key.exists():
        if (folder / "openhealth.sqlite3").exists():
            raise RuntimeError("Missing vault.key. Restore it alongside your database.")
        with os.fdopen(os.open(key, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as handle:
            handle.write(Fernet.generate_key())
    secret = key.read_bytes()
    Fernet(secret)
    with closing(connect(folder)) as db, db:
        db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS files(
                sha TEXT PRIMARY KEY, name TEXT NOT NULL, size INTEGER NOT NULL, category TEXT NOT NULL,
                created TEXT NOT NULL, content BLOB NOT NULL);
            CREATE TABLE IF NOT EXISTS entries(
                id TEXT PRIMARY KEY, day TEXT NOT NULL, kind TEXT NOT NULL, source TEXT NOT NULL,
                external TEXT NOT NULL, body TEXT NOT NULL, updated TEXT NOT NULL,
                file TEXT REFERENCES files(sha) ON DELETE SET NULL, UNIQUE(kind,source,external));
            CREATE INDEX IF NOT EXISTS by_day ON entries(day,kind);
            CREATE TABLE IF NOT EXISTS runs(
                id INTEGER PRIMARY KEY, source TEXT NOT NULL, started TEXT NOT NULL, ended TEXT,
                status TEXT NOT NULL, added INTEGER DEFAULT 0, changed INTEGER DEFAULT 0,
                unchanged INTEGER DEFAULT 0, detail TEXT DEFAULT '',
                file TEXT REFERENCES files(sha) ON DELETE SET NULL);
            CREATE TABLE IF NOT EXISTS clients(
                id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, scope TEXT NOT NULL, digest TEXT NOT NULL UNIQUE,
                created TEXT NOT NULL, used TEXT);
        """)
        db.execute("UPDATE runs SET status='error', ended=?, detail='Server stopped during sync.' "
                   "WHERE status='running'", (now(),))
        consolidate_memory(db)
    return secret


def get(db, key, default=None):
    row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    value = json.loads(row[0]) if row else default
    # A profile saved by an older version lacks the settings added since, so they take their defaults.
    return DEFAULTS | (value or {}) if key == "profile" else value


def put(db, key, obj):
    db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (key, encoded(obj)))


def archive(db, name, stream, category):
    stream.seek(0)
    sha = hashlib.file_digest(stream, "sha256").hexdigest()
    size = stream.seek(0, 2)
    stream.seek(0)
    result = db.execute("INSERT OR IGNORE INTO files VALUES(?,?,?,?,?,zeroblob(?))",
                        (sha, secure_filename(name)[:200] or "original", size, category, now(), size))
    if result.rowcount:
        with db.blobopen("files", "content", result.lastrowid) as blob:
            shutil.copyfileobj(stream, blob, length=1024 * 1024)
    return sha


def item(row, private=False):
    fields = ("id", "kind", "day", "source", "updated", "file") + (("external",) if private else ())
    return {key: row[key] for key in fields} | json.loads(row["body"])


def rows(db, *, traces=False):
    result = []
    for r in db.execute("SELECT * FROM entries ORDER BY rowid DESC"):
        entry = item(r)
        if not traces and "trace" in entry:
            entry["trace"] = bool(entry["trace"])
        result.append(entry)
    return result


def find(db, uid):
    row = db.execute("SELECT * FROM entries WHERE id=?", (uid,)).fetchone()
    if not row:
        raise Problem("Record not found.", 404)
    return row


def consolidate_memory(db):
    """Fold legacy notes into one editable document. Uploaded originals remain in the file archive."""
    notes = [item(r, private=True) for r in db.execute("SELECT * FROM entries WHERE kind='memory' ORDER BY rowid")]
    if not notes or (len(notes) == 1 and notes[0]["external"] == "memory.md"):
        return
    body = "\n\n".join(f"### {i['title']}\n\n{i['note']}" for i in notes)
    db.execute("DELETE FROM entries WHERE kind='memory'")
    save(db, "memory", max(i["day"] for i in notes), "Manual",
         {"title": "memory.md", "note": body}, external="memory.md")


def save(db, kind, day, source, data, *, external=None, file=None, replace_id=None, insert_id=None, merge=False):
    day = valid_day(day)
    body = clean(kind, data)
    if kind in ("daily", "journal"):
        external = day
    elif kind == "race_result":
        external = f"{day}:{body['distance']}"
    elif external is None and kind == "activity" and source != "Manual":
        identity = [day, body["sport"].lower(), body.get("time")]
        if not body.get("time"):
            identity.extend([body["duration"], body.get("distance")])
        external = encoded(identity)
    if replace_id:
        old = find(db, replace_id)
        if old["kind"] != kind or old["source"] != source:
            raise Problem("Cannot change a record's type or source.")
        if kind not in ("daily", "journal", "race_result"):
            external = old["external"]
    else:
        old = db.execute("SELECT * FROM entries WHERE kind=? AND source=? AND external=?",
                         (kind, source, external)).fetchone()
    if old:
        if merge and kind == "daily":
            previous = json.loads(old["body"])
            if "steps" in body and body["steps"] != previous.get("steps"):
                previous.pop("step_hours", None)
            body = previous | body
        if old["day"] == day and encoded(body) == old["body"] and (file is None or merge or file == old["file"]):
            return old["id"], "unchanged"
        try:
            db.execute("UPDATE entries SET body=?,day=?,external=?,updated=?,file=COALESCE(?,file) WHERE id=?",
                       (encoded(body), day, external, now(), file, old["id"]))
        except sqlite3.IntegrityError:
            raise Problem("A record for that day already exists.", 409) from None
        return old["id"], "changed"
    uid = insert_id or secrets.token_hex(12)
    db.execute("INSERT INTO entries(id,day,kind,source,external,body,updated,file) VALUES(?,?,?,?,?,?,?,?)",
               (uid, day, kind, text(source, "Source"), text(external or uid, "Identifier", 500),
                encoded(body), now(), file))
    return uid, "added"


class Run:
    def __init__(self, db, source):
        self.db = db
        self.counts = {"added": 0, "changed": 0, "unchanged": 0}
        self.notes = []
        self.file = None
        self.status = "success"
        self.id = db.execute("INSERT INTO runs(source,started,status) VALUES(?,?,'running')",
                             (source, now())).lastrowid
        db.commit()

    def add(self, kind, day, source, data, external=None):
        _, outcome = save(self.db, kind, day, source, data, external=external, file=self.file, merge=True)
        self.counts[outcome] += 1

    def warn(self, message):
        self.status = "partial"
        if len(self.notes) < 12:
            self.notes.append(message)

    def finish(self):
        self.db.execute("UPDATE runs SET ended=?,status=?,added=?,changed=?,unchanged=?,detail=?,file=? WHERE id=?",
                        (now(), self.status, *self.counts.values(), " ".join(self.notes)[:1700], self.file, self.id))
        self.db.commit()


@contextmanager
def tracked(db, source):
    run = Run(db, source)
    try:
        yield run
        run.finish()
    except Exception as exc:
        db.rollback()
        run.status = "error"
        run.counts = dict.fromkeys(run.counts, 0)
        run.file = None
        run.notes = [str(exc) if isinstance(exc, Problem) else "Unexpected processing error; see server logs."]
        run.finish()
        raise
