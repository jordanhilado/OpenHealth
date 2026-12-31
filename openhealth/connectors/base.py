"""Shared contract and helpers for self-hosted device/service connectors."""

import json
from datetime import UTC, date, datetime, timedelta

from cryptography.fernet import Fernet, InvalidToken

from .. import store
from ..model import Problem

HISTORY_EMPTY_MONTHS = 3
HISTORY_RETRY = timedelta(minutes=30)


def seal(db, key, field, value):
    store.put(db, field, Fernet(key).encrypt(store.encoded(value).encode()).decode())


def unseal(db, key, field, missing, invalid):
    content = store.get(db, field)
    if not content:
        raise Problem(missing, 409)
    try:
        return json.loads(Fernet(key).decrypt(content))
    except InvalidToken as exc:
        raise Problem(invalid, 409) from exc


class Connector:
    id = ""
    name = ""
    source = ""
    auth_type = "api_key"  # "oauth_dcr" | "api_key" | "account"
    local = False  # True when syncing needs no internet
    experimental = False  # True for a source that is not yet proven on many devices; the card says so
    description = ""
    max_window_days = 31
    history_chunk_days = 31
    capabilities = {}

    @property
    def auth_key(self):
        return f"conn:{self.id}:auth"

    @property
    def config_key(self):
        return f"conn:{self.id}:config"

    @property
    def history_key(self):
        return f"conn:{self.id}:history"

    def connected(self, db):
        return bool(store.get(db, self.auth_key))

    def can_sync(self):
        """False when this server cannot reach the source itself and another computer syncs for it."""
        return True

    def config(self, db):
        return store.get(db, self.config_key, {}) or {}

    def start_history(self, db, before):
        end = date.fromisoformat(before) - timedelta(days=1)
        store.put(db, self.history_key, {"end": end.isoformat(), "empty": 0, "done": False, "wait": None})

    def history_state(self, db):
        return store.get(db, self.history_key)

    def history_due(self, db):
        state = self.history_state(db)
        return bool(state and not state["done"] and (not state["wait"] or state["wait"] <= datetime.now(UTC).isoformat()))

    def history_step(self, db, key):
        if not self.history_due(db):
            return None
        state = self.history_state(db)
        end = date.fromisoformat(state["end"])
        start = end - timedelta(days=self.history_chunk_days - 1)
        try:
            run_id = self.poll(db, key, start.isoformat(), end.isoformat())
        except Problem:
            run_id = None
        row = run_id and db.execute("SELECT added+changed+unchanged, detail FROM runs WHERE id=?", (run_id,)).fetchone()
        if not row or "HTTP 429" in row[1] or "HTTP 401" in row[1]:
            state["wait"] = (datetime.now(UTC) + HISTORY_RETRY).isoformat(timespec="seconds")
        else:
            state["empty"] = 0 if row[0] else state["empty"] + 1
            state["end"] = (start - timedelta(days=1)).isoformat()
            state["done"] = state["empty"] >= HISTORY_EMPTY_MONTHS
            state["wait"] = None
        with db:
            store.put(db, self.history_key, state)
        return start.isoformat(), end.isoformat()

    def status(self, db, syncing=False):
        poll = db.execute("SELECT * FROM runs WHERE source=? ORDER BY id DESC LIMIT 1", (self.source,)).fetchone()
        received = db.execute(
            "SELECT max(ended) FROM runs WHERE source=? AND added+changed+unchanged>0", (self.source,)
        ).fetchone()[0]
        return {
            "id": self.id,
            "name": self.name,
            "source": self.source,
            "auth_type": self.auth_type,
            "description": self.description,
            "experimental": self.experimental,
            "connected": self.connected(db),
            "syncing": syncing,
            "poll": dict(poll) if poll else None,
            "received": received,
            "history": self.history_state(db),
            "capabilities": dict(self.capabilities),
            "config": self.config(db),
        }

    def authorize(self, db, key, data, origin, sid):
        raise Problem(f"{self.name} does not use browser OAuth authorization.")

    def exchange(self, db, key, args, sid):
        raise Problem(f"{self.name} does not use OAuth callbacks.")

    def connect(self, db, key, data):
        raise Problem(f"{self.name} does not accept direct API keys.")

    def disconnect(self, db, key, online=True):
        db.execute(
            "DELETE FROM settings WHERE key IN (?,?,?)",
            (self.auth_key, self.config_key, self.history_key),
        )
        return True

    def poll(self, db, key, start, end):
        raise NotImplementedError

    def fetch_missing_files(self, db, key, start, end):
        return None

    def entry_for(self, db, uid):
        row = store.find(db, uid)
        a = store.item(row, private=True)
        if a["kind"] != "activity":
            return None
        if a["source"] == self.source and a.get("external"):
            return a
        pid = a.get("provider_id")
        prefix = f"{self.id}:"
        if isinstance(pid, str) and pid.startswith(prefix):
            ext = pid.removeprefix(prefix)
            match = db.execute(
                "SELECT * FROM entries WHERE kind='activity' AND source=? AND external=?",
                (self.source, ext),
            ).fetchone()
            if match:
                return store.item(match, private=True)
        from .. import insights
        same = [
            store.item(r, private=True)
            for r in db.execute("SELECT * FROM entries WHERE kind='activity' AND source=? AND day=?", (self.source, a["day"]))
        ]
        return next((b for b in same if b.get("external") and insights.same_session(a, b)), None)

    def activity_detail(self, db, key, a, refresh=False):
        return {"available": False}

    def activity_fit(self, db, key, a):
        raise Problem(f"{self.name} does not support on-demand FIT downloads.", 404)

    def extra(self, db, key, tool, args):
        raise Problem(f"{self.name} does not expose extra tools.", 404)
