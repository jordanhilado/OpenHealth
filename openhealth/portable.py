import csv
import io
import json
import shutil
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile

from . import coach, connectors, store
from .insights import summarize
from .model import DAILY, Problem, profile, retired


def daily_csv(days):
    buf = io.StringIO(newline="")
    fields = ["day", *DAILY, "strain", "energy", "training", "workout_km", "effort_load"]
    writer = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(days)
    return buf.getvalue().encode("utf-8-sig")


def bundle(db):
    target = tempfile.TemporaryFile()
    with db:
        db.execute("BEGIN")
        settings = store.get(db, "profile")
        entries = [store.item(r, private=True) for r in db.execute("SELECT * FROM entries ORDER BY rowid")]
        files = [dict(f) for f in db.execute("SELECT rowid,sha,name,category,created,size FROM files")]
        with ZipFile(target, "w", compression=ZIP_DEFLATED, compresslevel=3) as z:
            for f in files:
                rowid = f.pop("rowid")
                with db.blobopen("files", "content", rowid, readonly=True) as blob, \
                        z.open(f"originals/{f['sha']}/{f['name']}", "w", force_zip64=True) as dest:
                    shutil.copyfileobj(blob, dest, length=1024 * 1024)
            z.writestr("openhealth.json", store.encoded({"version": 1, "profile": settings, "entries": entries,
                                                        "files": files, "created": store.now()}))
            z.writestr("memory.md", coach.memory(entries, settings, coach.device_status(db))["markdown"])
            z.writestr("daily.csv", daily_csv(summarize(entries, settings)[0]))
            z.writestr("history.json", store.encoded([dict(r) for r in db.execute("SELECT * FROM runs")]))
    target.seek(0)
    return target


def restore(db, path):
    with db, ZipFile(path) as z:
        db.execute("BEGIN IMMEDIATE")
        for table in ("entries", "files", "clients", "runs"):
            if db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone():
                raise Problem("Restore requires an empty, disconnected vault.")
        if connectors.any_connected(db) or not store.get(db, "owner"):
            raise Problem("Create an empty vault first. Disconnect all devices before restoring.")
        manifest = json.loads(z.read("openhealth.json"))
        if manifest.get("version") != 1:
            raise Problem("Unsupported backup version.")
        store.put(db, "profile", profile(manifest["profile"]))
        for f in manifest["files"]:
            with z.open(f"originals/{f['sha']}/{f['name']}") as src, tempfile.TemporaryFile() as tmp:
                shutil.copyfileobj(src, tmp)
                sha = store.archive(db, f["name"], tmp, f["category"])
            if sha != f["sha"]:
                raise Problem("Backup file checksum mismatch.")
            db.execute("UPDATE files SET created=? WHERE sha=?", (f["created"], sha))
        entries = [row for row in manifest["entries"] if not retired(row)]
        for row in entries:
            uid, outcome = store.save(db, row["kind"], row["day"], row["source"], row,
                                      external=row["external"], file=row["file"])
            if outcome != "added":
                raise Problem("Duplicate entry in backup.")
            db.execute("UPDATE entries SET id=?,updated=? WHERE id=?", (row["id"], row["updated"], uid))
        store.consolidate_memory(db)
        db.executemany("""INSERT INTO runs(id,source,started,ended,status,added,changed,unchanged,detail,file)
                          VALUES(:id,:source,:started,:ended,:status,:added,:changed,:unchanged,:detail,:file)""",
                       json.loads(z.read("history.json")))
    return len(entries)
