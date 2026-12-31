"""Reads a COROS watch near this computer for an OpenHealth server somewhere else.

The server keeps the watch key and signs the watch's challenge itself, so the key never
leaves the vault. This computer only relays the sign-in and uploads what it read.
"""

import asyncio
import json
import os
import time
from getpass import getpass
from pathlib import Path
from urllib.parse import urlsplit

import requests
from platformdirs import user_config_path

from ..model import Problem
from . import sync


def saved():
    return user_config_path("OpenHealth", appauthor=False) / "watch.json"


class Server:
    def __init__(self, address, token):
        url = urlsplit(address if "://" in address else "https://" + address)
        local = url.hostname in ("localhost", "127.0.0.1", "::1")
        if url.scheme not in ("https", "http") or not url.hostname or (url.scheme == "http" and not local):
            raise Problem("Give the server's https:// address. Plain http is only accepted for this computer.")
        self.root, self.token = f"{url.scheme}://{url.netloc}", token

    def call(self, method, path, body=None):
        try:
            reply = requests.request(method, self.root + path, json=body, timeout=(8, 180), allow_redirects=False,
                                     headers={"Authorization": f"Bearer {self.token}"})
            data = reply.json()
        except (requests.RequestException, ValueError):
            raise Problem(f"Cannot reach OpenHealth at {self.root}. Check the address and your connection.", 502) from None
        if reply.status_code != 200 or not isinstance(data, dict):
            raise Problem(data.get("error") if isinstance(data, dict) and data.get("error")
                          else f"OpenHealth answered HTTP {reply.status_code}.", reply.status_code)
        return data

    async def base(self):  # Asked for at the moment of sign-in: the message carries the time.
        return bytes.fromhex((await asyncio.to_thread(self.call, "GET", "/api/v1/watch"))["base"])

    async def sign(self, base, challenge):
        reply = await asyncio.to_thread(self.call, "POST", "/api/v1/watch/sign",
                                        {"base": base.hex(), "challenge": bytes(challenge).hex()})
        return bytes.fromhex(reply["signed"])


async def once(server):
    """One read of the watch, filed on the server. Returns the server's summary of the sync."""
    start = await asyncio.to_thread(server.call, "GET", "/api/v1/watch")
    link, label = await sync.reach(start.get("watch"))
    try:
        payload = await sync.gather(link, server, start.get("state") or {})
    finally:
        await link.close()
    return label, await asyncio.to_thread(server.call, "POST", "/api/v1/watch", sync.pack(payload) | {"watch": label})


def main(args):
    """`openhealth watch`. Returns the process exit code."""
    path = saved()
    kept = json.loads(path.read_text()) if path.is_file() else {}
    address = args.server or os.environ.get("OPENHEALTH_SERVER") or kept.get("server")
    if args.forget:
        path.unlink(missing_ok=True)
        print("Forgot the saved server and token.")
        return 0
    if not address:
        print("Give the server's address once: openhealth watch --server https://your-server:8443")
        return 2
    token = os.environ.get("OPENHEALTH_TOKEN") or (kept.get("token") if kept.get("server") == address else None)
    asked = not token
    if asked:
        print("Create a personal app token with read and write permission under Data sources → Personal API.")
        token = getpass("Token (hidden): ").strip()
    try:
        server = Server(address, token)
        if asked:
            server.call("GET", "/api/v1/watch")
            path.parent.mkdir(parents=True, exist_ok=True)
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as handle:
                json.dump({"server": address, "token": token}, handle)
            print(f"Saved for next time in {path}. Remove it with: openhealth watch --forget")
        while True:
            try:
                label, result = sync.run(once(server))
                print(f"{time.strftime('%H:%M')} {label}: {result['added']} new, {result['changed']} updated, "
                      f"{result['unchanged']} unchanged. {result.get('detail') or ''}".rstrip(), flush=True)
            except sync.Away as exc:
                if not args.every:
                    raise
                print(f"{time.strftime('%H:%M')} Watch not in range or busy with the phone.", flush=True)
            except Problem as exc:
                if not args.every or exc.status in (401, 403):
                    raise
                print(f"{time.strftime('%H:%M')} {exc}", flush=True)
            if not args.every:
                return 0
            time.sleep(max(5, args.every) * 60)
    except Problem as exc:
        print(str(exc))
        return 1
    except KeyboardInterrupt:
        print()
        return 130
