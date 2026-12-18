import argparse
import os
import shutil
import threading
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

from waitress import serve

from . import create_app, portable, store
from .model import Problem


def main():
    parser = argparse.ArgumentParser(description="OpenHealth single-owner server")
    commands = parser.add_subparsers(dest="action")
    commands.add_parser("serve")
    for name in ("backup", "restore"):
        commands.add_parser(name).add_argument("file", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    if args.action in ("backup", "restore"):
        root = Path(os.environ.get("OPENHEALTH_DATA", "data"))
        if not (root / "openhealth.sqlite3").is_file():
            parser.error("Set up your vault in the web app first.")
        with closing(store.connect(root)) as db:
            if args.action == "restore":
                try:
                    count = portable.restore(db, args.file)
                except Problem as exc:
                    parser.error(str(exc))
                print(f"Restored {count} records. Reconnect integrations in Data sources.")
            else:
                with portable.bundle(db) as tmp, args.file.open("xb") as output:
                    shutil.copyfileobj(tmp, output)
                print(f"Saved private backup to {args.file}.")
        return
    app = create_app()
    origin = app.config["ORIGIN"]
    port = int(os.environ.get("OPENHEALTH_PORT", urlsplit(origin).port or 8787))
    bind = os.environ.get("OPENHEALTH_BIND", "127.0.0.1")
    done = threading.Event()

    def scheduler():
        while not done.wait(30):
            try:
                app.extensions["auto_sync"]()
            except Exception:
                app.logger.exception("Could not schedule COROS sync")
    threading.Thread(target=scheduler, daemon=True, name="openhealth-scheduler").start()
    print(f"OpenHealth: {origin} | Data: {app.config['DATA']}", flush=True)
    try:
        serve(app, host=bind, port=port, threads=6, max_request_body_size=513 * 1024**2,
              clear_untrusted_proxy_headers=True, channel_timeout=600)
    finally:
        done.set()


if __name__ == "__main__":
    main()
