"""COROS connector adapter backed by openhealth.coros (preserves existing vault keys and behavior)."""

from .. import coros, store
from .base import Connector


class CorosConnector(Connector):
    id = "coros"
    name = "COROS"
    source = "COROS"
    auth_type = "oauth_dcr"
    description = "Read workouts, sleep, HRV and daily health via COROS OAuth + MCP. No Partner API approval needed."
    capabilities = {
        "daily": True,
        "sleep": True,
        "activities": True,
        "fit_download": True,
        "activity_detail": True,
        "history_backfill": True,
        "extra_tools": True,
        "sleep_samples": True,
    }

    @property
    def auth_key(self):
        return "coros"

    @property
    def config_key(self):
        return "coros_client"

    @property
    def history_key(self):
        return "coros_history"

    def connected(self, db):
        return bool(store.get(db, "coros"))

    def config(self, db):
        client = store.get(db, "coros_client", {}) or {}
        return {"region": client.get("region", "us")}

    def status(self, db, syncing=False):
        return super().status(db, syncing=syncing) | {"extras": list(coros.EXTRAS)}

    def authorize(self, db, key, data, origin, sid):
        return coros.authorize(db, key, data.get("region"), origin, sid)

    def exchange(self, db, key, args, sid):
        coros.exchange(db, key, args, sid)

    def disconnect(self, db, key, online=True):
        return coros.disconnect(db, key, online=online)

    def poll(self, db, key, start, end):
        return coros.poll(db, key, start, end)

    def start_history(self, db, before):
        coros.start_history(db, before)

    def history_due(self, db):
        return coros.history_due(db)

    def history_step(self, db, key):
        return coros.history_step(db, key)

    def fetch_missing_files(self, db, key, start, end):
        return coros.fetch_missing_files(db, key, start, end)

    def entry_for(self, db, uid):
        return coros.coros_entry(db, uid)

    def cached_detail(self, db, a):
        cached = store.get(db, f"coros_activity:{a['external']}")
        if not cached:
            return None
        return {
            "available": True,
            "provider": "COROS",
            "can_fit": True,
            "fit_note": "Uses one of COROS’s 50 file exports per day. Stays on this device.",
            **cached,
        }

    def activity_detail(self, db, key, a, refresh=False):
        detail = coros.activity_detail(db, key, a, refresh)
        return {
            "available": True,
            "provider": "COROS",
            "can_fit": True,
            "fit_note": "Uses one of COROS’s 50 file exports per day. Stays on this device.",
            **detail,
        }

    def activity_fit(self, db, key, a):
        return coros.activity_fit(db, key, a)

    def extra(self, db, key, tool, args):
        return coros.extra(db, key, tool, args)
