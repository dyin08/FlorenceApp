"""SQLite with one connection and one lock: a single writer keeps turns in order."""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = (Path(__file__).resolve().parent / "schema.sql").read_text()


class Clock:
    """Server clock with an offset, so tests and the demo can move time."""

    def __init__(self):
        self.offset = timedelta(0)
        self.fixed: datetime | None = None

    def now(self) -> datetime:
        if self.fixed is not None:
            return self.fixed
        return datetime.now(timezone.utc) + self.offset

    def set(self, when: datetime | None):
        self.fixed = when.astimezone(timezone.utc) if when else None


clock = Clock()


def iso(dt: datetime | None) -> str | None:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds") if dt else None


def parse_iso(s: str | None) -> datetime | None:
    if not s:
        return None
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


class DB:
    def __init__(self, path: str | None = None):
        self.path = path or os.environ.get("FLORENCE_DB") or str(ROOT / "data" / "florence.db")
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock:
            for p in ("journal_mode=WAL", "synchronous=NORMAL", "foreign_keys=ON", "busy_timeout=5000"):
                self.conn.execute(f"PRAGMA {p}")
            self.conn.executescript(SCHEMA)
            cols = {r[1] for r in self.conn.execute("PRAGMA table_info(families)")}
            if "household" not in cols:  # a database made before household names
                self.conn.execute("ALTER TABLE families ADD COLUMN household TEXT")

    @contextmanager
    def tx(self):
        """One write transaction. Nested calls join the outer one."""
        with self.lock:
            if self.conn.in_transaction:
                yield self.conn
                return
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                yield self.conn
                self.conn.execute("COMMIT")
            except BaseException:
                self.conn.execute("ROLLBACK")
                raise

    def q(self, sql: str, args=()) -> list[sqlite3.Row]:
        with self.lock:
            return self.conn.execute(sql, args).fetchall()

    def q1(self, sql: str, args=()) -> sqlite3.Row | None:
        with self.lock:
            return self.conn.execute(sql, args).fetchone()

    def close(self):
        with self.lock:
            self.conn.close()


def j(v) -> str:
    return json.dumps(v, separators=(",", ":"), default=str)


def unj(s, default=None):
    if s is None or s == "":
        return default
    return json.loads(s)
