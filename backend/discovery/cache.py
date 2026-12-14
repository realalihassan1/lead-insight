"""Small SQLite-backed TTL cache and a per-provider rate limiter.

The cache lives in the application's existing SQLite database (its own
table), so no new infrastructure is introduced.
"""

import json
import sqlite3
import threading
import time
from pathlib import Path

from config.settings import settings

_lock = threading.Lock()


def _con():
    path = Path(settings.database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(path, timeout=30)
    c.execute(
        "CREATE TABLE IF NOT EXISTS discovery_cache ("
        " key TEXT PRIMARY KEY, payload TEXT NOT NULL, created_at REAL NOT NULL)"
    )
    return c


def get(key, ttl_seconds):
    if ttl_seconds <= 0:
        return None
    try:
        with _lock, _con() as c:
            row = c.execute("SELECT payload, created_at FROM discovery_cache WHERE key = ?", (key,)).fetchone()
    except sqlite3.Error:
        return None
    if not row or time.time() - float(row[1]) > ttl_seconds:
        return None
    try:
        return json.loads(row[0])
    except ValueError:
        return None


def put(key, value):
    try:
        with _lock, _con() as c:
            c.execute(
                "INSERT OR REPLACE INTO discovery_cache (key, payload, created_at) VALUES (?, ?, ?)",
                (key, json.dumps(value, ensure_ascii=False), time.time()),
            )
            c.commit()
    except sqlite3.Error:
        pass


class RateLimiter:
    """Minimum interval between calls, shared across threads."""

    def __init__(self, min_interval_seconds):
        self.min_interval = float(min_interval_seconds)
        self._last = 0.0
        self._lock = threading.Lock()

    def wait(self):
        with self._lock:
            delay = self.min_interval - (time.monotonic() - self._last)
            if delay > 0:
                time.sleep(delay)
            self._last = time.monotonic()
