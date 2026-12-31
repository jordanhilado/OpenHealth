"""COROS watch read directly over Bluetooth. COROS's servers are used once, to fetch the key the watch checks."""

import secrets
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from .. import store
from ..corosble import account, sync
from ..model import Problem, text
from .base import Connector, seal, unseal


class CorosWatchConnector(Connector):
    id = "coroswatch"
    name = "COROS Watch"
    source = "COROS Watch"
    auth_type = "account"
    local = True
    experimental = True
    description = ("Read activities, sleep, steps and heart rate straight from a COROS watch over Bluetooth. "
                   "COROS's servers are contacted once, when you connect.")
    capabilities = {
        "daily": True,
        "sleep": True,
        "activities": True,
        "fit_download": False,
        "activity_detail": False,
        "history_backfill": False,
        "extra_tools": False,
        "sleep_samples": False,
        "bluetooth": True,
    }

    @property
    def state_key(self):
        return f"conn:{self.id}:state"

    @property
    def cache_key(self):
        return f"conn:{self.id}:recent"

    def can_sync(self):
        return sync.bluetooth()

    def _key(self, db, key):
        return unseal(db, key, self.auth_key, "Connect your COROS watch before syncing.",
                      "Cannot unlock the saved watch key. Disconnect and connect the watch again.")

    def status(self, db, syncing=False):
        state = store.get(db, self.state_key, {}) or {}
        return super().status(db, syncing=syncing) | {"bluetooth": sync.bluetooth(), "device": state.get("device")}

    def connect(self, db, key, data):
        email = text(data.get("email"), "COROS email", 254)
        password = data.get("password")
        if not isinstance(password, str) or not 1 <= len(password) <= 256:
            raise Problem("Enter your COROS password.")
        region = data.get("region") or "us"
        if region not in account.REGIONS:
            raise Problem("Choose a COROS account region.")
        try:
            watch_key = account.decode_key(account.login(email, password, region, secrets.token_hex(16)))
        except account.AccountError as exc:
            raise Problem(str(exc), 502) from None
        seal(db, key, self.auth_key, watch_key)
        store.put(db, self.config_key, {"region": region, "account": watch_key["user"][-4:],
                                        "hour24": data.get("hour24") in (True, "on", "true", "1")})

    def disconnect(self, db, key, online=True):
        db.execute("DELETE FROM settings WHERE key LIKE ?", (f"conn:{self.id}:%",))
        return True

    def begin(self, db, key):
        """What a computer near the watch needs to start: the first sign-in message and where to read from."""
        auth = account.WatchAuth(self._key(db, key), self.config(db).get("hour24", False))
        state = store.get(db, self.state_key, {}) or {}
        return {"base": auth.base.hex(), "watch": self.config(db).get("watch"),
                "state": {k: state[k] for k in ("base", "cursor") if k in state}}

    def sign(self, db, key, base, challenge):
        try:
            return sync.sign_for(self._key(db, key), self.config(db).get("hour24", False), base, challenge).hex()
        except account.AccountError as exc:
            raise Problem(str(exc), 409) from None

    def receive(self, db, key, payload, label=None):
        """Files what was read from the watch, here or by another computer. Returns the run's id."""
        zone = ZoneInfo(store.get(db, "profile")["timezone"])
        with store.tracked(db, self.source) as run:
            state, cache = sync.apply(run, payload, store.get(db, self.state_key, {}), store.get(db, self.cache_key, {}),
                                      zone, self.source)
            store.put(db, self.cache_key, cache)
            state.pop("blocked", None)
            store.put(db, self.state_key, state)
            if label and self.config(db).get("watch") != label:
                store.put(db, self.config_key, self.config(db) | {"watch": label[:60]})
        return run.id

    def poll(self, db, key, start, end, background=False):
        """Reads the watch from this computer. The dates are ignored: the watch gives what it holds.
        In the background a watch that is away is normal, so nothing is recorded and the search is spaced out."""
        watch_key = self._key(db, key)
        config = self.config(db)
        state = store.get(db, self.state_key, {}) or {}
        if background:
            pause = timedelta(minutes=max(15, store.get(db, "profile")["sync_minutes"]))
            if not sync.bluetooth() or state.get("blocked") or (
                    state.get("looked") and datetime.now(UTC) - datetime.fromisoformat(state["looked"]) < pause):
                return None
            with db:
                store.put(db, self.state_key, state | {"looked": datetime.now(UTC).isoformat(timespec="seconds")})
        try:
            payload, label = sync.read_watch(watch_key, config.get("hour24", False), state, config.get("watch"))
        except (sync.Away, sync.Blocked) as exc:
            if isinstance(exc, sync.Blocked):  # Trying again unasked would only be stopped again.
                with db:
                    store.put(db, self.state_key, (store.get(db, self.state_key, {}) or {}) | {"blocked": True})
            if background:
                return None
            raise self._failed(db, exc)
        except Problem as exc:
            raise self._failed(db, exc)
        return self.receive(db, key, payload, label)

    def _failed(self, db, exc):
        # A sync the owner asked for leaves its reason in the sync history.
        try:
            with store.tracked(db, self.source):
                raise exc
        except Problem:
            return exc
