"""Store texts, run the gates, gather bursts into turns, and work the turns in order."""
from __future__ import annotations

import hashlib
import os
import re
import secrets
import threading
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import gates, reply
from .db import DB, clock, iso, j, parse_iso
from .textutil import MAX_BODY, clean_text, is_blank
from .turns import process_turn

QUIET_S = float(os.environ.get("FLORENCE_QUIET_S", "2.5"))
CAP_S = float(os.environ.get("FLORENCE_CAP_S", "8"))
SKEW = timedelta(minutes=2)
MAX_OFFLINE = timedelta(days=7)


class Refused(Exception):
    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status, self.code = status, code


def new_family(db: DB, tz: str, parent: str = "Dana", child: str = "Sam", age: int | None = 7,
               diagnoses: str | None = "autism, epilepsy", greet: bool = True, now: datetime | None = None,
               household: str | None = "Nora") -> dict:
    try:
        ZoneInfo(tz)
    except Exception:  # noqa: BLE001
        tz = "America/New_York"
    now = now or clock.now()
    token, share = secrets.token_urlsafe(18), secrets.token_urlsafe(18)
    with db.tx() as conn:
        cur = conn.execute("INSERT INTO families (token, share_token, tz, parent_name, child_name, child_age, diagnoses, "
                           "profile_source, household, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                           (token, share, tz, parent, child, age, diagnoses, j({"set_at": "start"}), household, iso(now)))
        fid = cur.lastrowid
        if greet:
            text = reply.FIRST_TEXT.format(parent=parent.lower(), child=child.lower())
            conn.execute("INSERT INTO messages (family_id, direction, client_id, body_raw, body, received_at, anchor_at, time_source, meta) "
                         "VALUES (?,?,?,?,?,?,?,?,?)", (fid, "out", "hello", text, text, iso(now), iso(now), "server", j({"kind": "hello"})))
    return {"id": fid, "token": token, "share_token": share}


def family_by_token(db: DB, token: str):
    if not token or len(token) > 64:
        return None
    return db.q1("SELECT * FROM families WHERE token=?", (token,))


_LONE_SURROGATE = re.compile("[\ud800-\udfff]")


def _hash(body_raw: str, answer_to, option_id) -> str:
    return hashlib.sha256(f"{body_raw}\x00{answer_to}\x00{option_id}".encode()).hexdigest()


def ingest(db: DB, fam, client_id: str, body_raw: str, composed_at: str | None = None, answer_to: int | None = None,
           option_id: str | None = None, anchor_override: datetime | None = None, now: datetime | None = None) -> dict:
    """Store one inbound text. Idempotent on client_id; a reused id with a different body is refused."""
    if not client_id or len(client_id) > 80:
        raise Refused(400, "bad_client_id")
    if body_raw is None or len(body_raw) > MAX_BODY * 2:
        raise Refused(413, "too_long")
    body = clean_text(body_raw)
    if len(body) > MAX_BODY:
        raise Refused(413, "too_long")  # never cut the end off: it may be "actually, that wasn't a seizure"
    if is_blank(body):
        raise Refused(400, "empty")
    body_raw = _LONE_SURROGATE.sub("\ufffd", body_raw)  # sqlite and sha256 both refuse these
    h = _hash(body_raw, answer_to, option_id)
    now = now or clock.now()
    with db.tx() as conn:
        old = conn.execute("SELECT * FROM messages WHERE family_id=? AND direction='in' AND client_id=?",
                           (fam["id"], client_id)).fetchone()
        if old is not None:
            if old["payload_hash"] != h:
                raise Refused(409, "client_id_reused")
            return {"id": old["id"], "duplicate": True, "gate": None}
        source, anchor = "server", now
        if anchor_override is not None:
            source, anchor = "phone", anchor_override
        elif composed_at:
            try:
                c = parse_iso(composed_at)
            except ValueError:
                c = None
            if c is not None and c <= now + SKEW and now - c <= MAX_OFFLINE:
                source, anchor = "phone", min(c, now)
            else:
                source = "untrusted"
        cur = conn.execute(
            "INSERT INTO messages (family_id, direction, client_id, payload_hash, body_raw, body, composed_at, received_at, anchor_at, "
            "time_source, answer_to, option_id, meta) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (fam["id"], "in", client_id, h, body_raw[:MAX_BODY * 2], body, composed_at, iso(now), iso(anchor), source,
             answer_to, option_id, j({})))
        mid = cur.lastrowid
        hits = gates.check(body) if not answer_to else []
        for i, g in enumerate(hits):
            conn.execute("INSERT INTO messages (family_id, direction, client_id, body_raw, body, received_at, anchor_at, time_source, meta) "
                         "VALUES (?,?,?,?,?,?,?,?,?)", (fam["id"], "out", f"gate-{mid}-{i}", g.reply, g.reply, iso(now), iso(now),
                                                        "server", j({"kind": "gate", "gate": g.kind, "variant": g.variant})))
        if hits:
            conn.execute("UPDATE messages SET meta=? WHERE id=?", (j({"gates": [g.kind for g in hits]}), mid))
    return {"id": mid, "duplicate": False, "gate": [g.kind for g in hits] or None}


# ------------------------------------------------------------------- gather

def gather(db: DB, family_id: int | None = None, force: bool = False, now: datetime | None = None) -> list[int]:
    """Close bursts: a quiet window of QUIET_S that slides with each text, capped at CAP_S.
    Button answers close at once. Returns new turn ids."""
    now = now or clock.now()
    made = []
    with db.tx() as conn:
        fams = [family_id] if family_id else [r[0] for r in conn.execute(
            "SELECT DISTINCT family_id FROM messages WHERE direction='in' AND turn_id IS NULL").fetchall()]
        for fid in fams:
            rows = conn.execute("SELECT * FROM messages WHERE family_id=? AND direction='in' AND turn_id IS NULL ORDER BY id",
                                (fid,)).fetchall()
            if not rows:
                continue
            first, last = parse_iso(rows[0]["received_at"]), parse_iso(rows[-1]["received_at"])
            button = any(r["answer_to"] for r in rows)
            if not (force or button or (now - last).total_seconds() >= QUIET_S or (now - first).total_seconds() >= CAP_S):
                continue
            # a button answer is its own turn, so it binds only to its question
            batches, cur = [], []
            for r in rows:
                if r["answer_to"]:
                    if cur:
                        batches.append(cur)
                    batches.append([r])
                    cur = []
                else:
                    cur.append(r)
            if cur:
                batches.append(cur)
            for b in batches:
                t = conn.execute("INSERT INTO turns (family_id, state, anchor_at, created_at) VALUES (?,?,?,?)",
                                 (fid, "ready", b[-1]["anchor_at"], iso(now)))
                conn.execute("UPDATE messages SET turn_id=? WHERE id IN (%s)" % ",".join("?" * len(b)),
                             [t.lastrowid] + [r["id"] for r in b])
                made.append(t.lastrowid)
    return made


def work_once(db: DB, family_id: int | None = None, now: datetime | None = None) -> int:
    """Process every runnable turn in id order. Returns how many ran."""
    now = now or clock.now()
    sql = "SELECT id, state, next_attempt_at FROM turns WHERE state IN ('ready','retry')"
    args: list = []
    if family_id:
        sql += " AND family_id=?"
        args.append(family_id)
    n = 0
    for t in db.q(sql + " ORDER BY id", args):
        if t["state"] == "retry" and t["next_attempt_at"] and parse_iso(t["next_attempt_at"]) > now:
            continue
        process_turn(db, t["id"], now=now)
        n += 1
    return n


def recover(db: DB) -> int:
    """At startup: a turn left in processing by a crash runs again from its stored reading."""
    with db.tx() as conn:
        return conn.execute("UPDATE turns SET state='ready' WHERE state='processing'").rowcount


def busy(db: DB, family_id: int) -> bool:
    return db.q1("SELECT 1 FROM messages WHERE family_id=? AND direction='in' AND turn_id IS NULL "
                 "UNION SELECT 1 FROM turns WHERE family_id=? AND state IN ('ready','processing','retry')",
                 (family_id, family_id)) is not None


def flush(db: DB, family_id: int | None = None, now: datetime | None = None):
    """Close and process everything now (seeding, tests)."""
    gather(db, family_id, force=True, now=now)
    work_once(db, family_id, now=now)


class Worker(threading.Thread):
    def __init__(self, db: DB, interval: float = 0.25):
        super().__init__(daemon=True, name="turn-worker")
        self.db, self.interval = db, interval
        self.stop_event = threading.Event()

    def run(self):
        while not self.stop_event.is_set():
            try:
                gather(self.db)
                work_once(self.db)
            except Exception as ex:  # noqa: BLE001  the loop must survive one bad turn
                print("worker:", repr(ex))
            time.sleep(self.interval)

    def stop(self):
        self.stop_event.set()
