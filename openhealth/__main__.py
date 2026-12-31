import argparse
import logging
import os
import shutil
import sqlite3
import sys
import threading
import webbrowser
from contextlib import closing, contextmanager
from getpass import getpass
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import BadZipFile

from waitress import create_server

from . import __version__, backups, create_app, portable, store
from .model import Problem


def main():
    parser = argparse.ArgumentParser(description="OpenHealth single-owner server")
    parser.add_argument("--version", action="version", version=f"OpenHealth {__version__}")
    parser.add_argument("--no-browser", action="store_true", help="Do not open the dashboard on startup")
    commands = parser.add_subparsers(dest="action")
    serve = commands.add_parser("serve", help="Start the dashboard (default)")
    serve.add_argument("--no-browser", action="store_true", default=argparse.SUPPRESS)
    commands.add_parser("data-dir", help="Show the vault location without creating it")
    commands.add_parser("setup-code", help="Show the one-time code for a new server")
    for name in ("backup", "restore"):
        commands.add_parser(name).add_argument("file", type=Path)
    watch = commands.add_parser("watch", help="Read a COROS watch near this computer for a server elsewhere")
    watch.add_argument("--server", help="The server's https:// address; remembered after the first run")
    watch.add_argument("--every", type=int, metavar="MINUTES", help="Keep running and read again this often")
    watch.add_argument("--forget", action="store_true", help="Remove the saved server address and token")
    args = parser.parse_args()
    os.umask(0o077)
    if args.action == "watch":
        from .corosble import bridge
        sys.exit(bridge.main(args))
    try:
        root = store.data_directory()
    except RuntimeError as exc:
        parser.error(str(exc))
    if args.action == "data-dir":
        print(root)
        return
    if args.action == "setup-code":
        try:
            print((root / "setup-code").read_text().strip())
        except FileNotFoundError:
            parser.error("No pending code. Start the server first. Local or already configured vaults need no code.")
        return
    if args.action in ("backup", "restore"):
        if not (root / "openhealth.sqlite3").is_file():
            parser.error("Set up your vault in the web app first.")
        with closing(store.connect(root)) as db:
            if args.action == "restore":
                try:
                    if args.file.suffix.lower() == ".ohbackup":
                        with args.file.open("rb") as source:
                            count = backups.restore(db, source, getpass("Backup passphrase: "))
                    else:
                        count = portable.restore(db, args.file)
                except (Problem, BadZipFile, OSError) as exc:
                    parser.error(str(exc))
                print(f"Restored {count} records. Reconnect integrations in Data sources.")
            else:
                with portable.bundle(db) as tmp, args.file.open("xb") as output:
                    shutil.copyfileobj(tmp, output)
                print(f"Saved private backup to {args.file}.")
        return
    logging.basicConfig()
    try:
        run(create_app(root), not args.no_browser and sys.stdout and sys.stdout.isatty())
    except (OSError, RuntimeError, ValueError) as exc:
        parser.error(str(exc))


@contextmanager
def serving(app, **listen):
    server = create_server(app, **listen, threads=6, max_request_body_size=513 * 1024**2,
                           clear_untrusted_proxy_headers=True, channel_timeout=600)
    done = threading.Event()

    def scheduler():
        while not done.wait(30):
            try:
                app.extensions["auto_sync"]()
            except Exception:
                app.logger.exception("Could not schedule device sync")
            try:
                app.extensions["auto_backup"]()
            except (Problem, OSError, sqlite3.Error):
                app.logger.exception("Could not create automatic backup")
    try:
        threading.Thread(target=scheduler, daemon=True, name="openhealth-scheduler").start()
        yield server
    finally:
        done.set()
        server.close()


def run(app, open_browser):
    origin = app.config["ORIGIN"]
    url = urlsplit(origin)
    port = int(os.environ.get("OPENHEALTH_PORT", url.port or 8787))
    bind = os.environ.get("OPENHEALTH_BIND", "127.0.0.1")
    with serving(app, host=bind, port=port) as server:
        print(f"OpenHealth: {origin} | Data: {app.config['DATA']}", flush=True)
        if (app.config["DATA"] / "setup-code").is_file():
            print("First run: use 'python -m openhealth setup-code' on the server "
                  "or 'docker compose exec openhealth cat /data/setup-code'.", flush=True)
        if open_browser and bind == "127.0.0.1" and url.hostname in ("127.0.0.1", "localhost"):
            if not webbrowser.open(origin):
                print(f"Open {origin} in your browser.", flush=True)
        server.run()


if __name__ == "__main__":
    main()
