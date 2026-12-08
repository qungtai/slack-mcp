"""Response cache for read-only Web API calls: sqlite3 in the user cache dir, keyed by token, method and params.

Only methods the guard classifies as reads are ever stored, failed responses never are, and one
token's entries are invisible to another. SLACK_MCP_CACHE_TTL=0 disables the cache entirely.
"""
import hashlib
import json
import os
import sqlite3
import time
from contextlib import closing

from .config import settings

STABLE_METHODS = {"users.info", "users.list", "team.info", "emoji.list", "bots.info", "auth.test"}
STABLE_TTL_S, READ_TTL_S = 3600, 300
# Reads whose responses must stay live: a download job is polled for completion and a socket URL is single use.
NEVER_CACHED = {"slacklists.download.get", "apps.connections.open"}


def _dir():
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(base, "slack-mcp")


def _path():
    return os.path.join(_dir(), "responses.sqlite3")


def ttl(method):
    """Seconds a method's responses stay fresh; 0 means do not cache."""
    name = method.lower()
    if name in NEVER_CACHED:
        return 0
    override = settings.cache_ttl
    if override is not None:
        return override
    return STABLE_TTL_S if name in STABLE_METHODS else READ_TTL_S


def _key(token, method, payload):
    identity = hashlib.sha256(token.encode()).hexdigest()
    params = json.dumps(payload or {}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(f"{identity}\n{method}\n{params}".encode()).hexdigest()


def _connect():
    os.makedirs(_dir(), exist_ok=True)
    db = sqlite3.connect(_path(), isolation_level=None)  # autocommit: every statement here is a single row
    db.execute("CREATE TABLE IF NOT EXISTS responses (key TEXT PRIMARY KEY, expires REAL NOT NULL, body TEXT NOT NULL)")
    return db


def get(token, method, payload):
    """The cached response for this token, method and params, or None."""
    if not ttl(method):
        return None
    key = _key(token, method, payload)
    with closing(_connect()) as db:
        row = db.execute("SELECT body, expires FROM responses WHERE key = ?", (key,)).fetchone()
        if row is None:
            return None
        body, expires = row
        if expires < time.time():
            db.execute("DELETE FROM responses WHERE key = ?", (key,))
            return None
        return json.loads(body)


def put(token, method, payload, response):
    """Store a successful response; failures and uncacheable methods are skipped."""
    seconds = ttl(method)
    if not seconds or not response.get("ok"):
        return
    with closing(_connect()) as db:
        db.execute("INSERT OR REPLACE INTO responses (key, expires, body) VALUES (?, ?, ?)",
                   (_key(token, method, payload), time.time() + seconds, json.dumps(response)))


def clear():
    """Drop every cached response; returns how many were stored. Touches only local state."""
    if not os.path.exists(_path()):
        return 0
    with closing(_connect()) as db:
        count = db.execute("SELECT COUNT(*) FROM responses").fetchone()[0]
        db.execute("DELETE FROM responses")
        return count
