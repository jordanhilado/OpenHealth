"""Registry of self-hosted device and health service connectors."""

from ..model import Problem
from .coros import CorosConnector
from .coroswatch import CorosWatchConnector
from .garmin import GarminConnector
from .intervals import IntervalsConnector

REGISTRY = {c.id: c for c in (CorosConnector(), CorosWatchConnector(), GarminConnector(), IntervalsConnector())}


def all():
    return list(REGISTRY.values())


def get(cid):
    connector = REGISTRY.get(cid)
    if not connector:
        raise Problem("Unknown data source connector.", 404)
    return connector


def connected(db):
    return [c for c in REGISTRY.values() if c.connected(db)]


def any_connected(db):
    return any(c.connected(db) for c in REGISTRY.values())


def for_activity(db, uid):
    """Find the connector and provider activity row backing an activity entry."""
    for c in REGISTRY.values():
        entry = c.entry_for(db, uid)
        if entry:
            return c, entry
    return None, None
