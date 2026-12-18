"""The record: entries with append-only revisions, changesets, undo and questions.

No row is ever deleted or updated in place except two pointers: an entry's
head_rev (moved only if it still points where the writer expected) and a
changeset's reverted_by.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta

from .db import iso, j, parse_iso, unj

REV_FIELDS = ["status", "certainty", "kind", "count_min", "count_max", "count_text", "duration_s", "duration_max_s",
              "duration_bound", "duration_approx", "duration_text", "date_start", "date_end", "part", "time_local",
              "precision", "time_text", "time_flags", "scope", "drug_key", "drug_text", "dose_json", "med_change",
              "confirmed", "dose_event", "reporter", "tags", "words", "sources", "note_reason"]
JSON_FIELDS = {"time_flags", "dose_json", "tags", "sources"}
UNDO_WINDOW = timedelta(hours=24)
QUESTION_TTL = timedelta(hours=12)


class Conflict(Exception):
    """The entry moved since the writer read it."""


def _enc(field: str, v):
    if field in JSON_FIELDS:
        return None if v is None else j(v)
    return v


def rev_dict(row: sqlite3.Row | dict | None) -> dict | None:
    if row is None:
        return None
    d = dict(row)
    for k in JSON_FIELDS:
        if k in d:
            d[k] = unj(d[k], [] if k in {"time_flags", "tags", "sources"} else None)
    return d


def current(conn, entry_id: int) -> dict | None:
    row = conn.execute("SELECT e.family_id, e.head_rev, r.* FROM entries e JOIN entry_revisions r "
                       "ON r.entry_id = e.id AND r.rev = e.head_rev WHERE e.id = ?", (entry_id,)).fetchone()
    return rev_dict(row)


def revision(conn, entry_id: int, rev: int) -> dict | None:
    return rev_dict(conn.execute("SELECT * FROM entry_revisions WHERE entry_id=? AND rev=?", (entry_id, rev)).fetchone())


def history(conn, entry_id: int) -> list[dict]:
    rows = conn.execute("SELECT r.*, c.kind AS cs_kind, c.summary AS cs_summary FROM entry_revisions r "
                        "JOIN changesets c ON c.id = r.changeset_id WHERE r.entry_id=? ORDER BY r.rev", (entry_id,)).fetchall()
    return [rev_dict(r) for r in rows]


def active_entries(conn, family_id: int, kinds: list[str] | None = None, date_from: str | None = None,
                   date_to: str | None = None) -> list[dict]:
    sql = ("SELECT e.family_id, e.head_rev, r.* FROM entries e JOIN entry_revisions r ON r.entry_id=e.id AND r.rev=e.head_rev "
           "WHERE e.family_id=? AND r.status='active'")
    args: list = [family_id]
    if kinds:
        sql += " AND r.kind IN (%s)" % ",".join("?" * len(kinds))
        args += kinds
    if date_from:
        sql += " AND r.date_end >= ?"
        args.append(date_from)
    if date_to:
        sql += " AND r.date_start <= ?"
        args.append(date_to)
    sql += " ORDER BY r.date_start DESC, r.time_local DESC, e.id DESC"
    return [rev_dict(r) for r in conn.execute(sql, args).fetchall()]


# --------------------------------------------------------------- changesets

class Changeset:
    def __init__(self, conn, family_id: int, kind: str, now: datetime, turn_id: int | None = None,
                 reverts_id: int | None = None):
        self.conn, self.family_id, self.kind, self.now = conn, family_id, kind, now
        cur = conn.execute("INSERT INTO changesets (family_id, turn_id, kind, reverts_id, summary, items, created_at) "
                           "VALUES (?,?,?,?,?,?,?)", (family_id, turn_id, kind, reverts_id, "", "[]", iso(now)))
        self.id = cur.lastrowid
        self.items: list[dict] = []

    def _insert_rev(self, entry_id: int, rev: int, fields: dict):
        cols = ["entry_id", "rev", "changeset_id", "created_at"] + REV_FIELDS
        vals = [entry_id, rev, self.id, iso(self.now)] + [_enc(f, fields.get(f)) for f in REV_FIELDS]
        self.conn.execute("INSERT INTO entry_revisions (%s) VALUES (%s)" % (",".join(cols), ",".join("?" * len(cols))), vals)

    def create(self, fields: dict) -> int:
        f = _defaults(fields)
        cur = self.conn.execute("INSERT INTO entries (family_id, head_rev, created_at) VALUES (?,?,?)",
                                (self.family_id, 1, iso(self.now)))
        eid = cur.lastrowid
        self._insert_rev(eid, 1, f)
        self.items.append({"entry": eid, "before": None, "after": 1})
        return eid

    def revise(self, entry_id: int, expected_rev: int, changes: dict) -> int:
        cur = current(self.conn, entry_id)
        if cur is None or cur["family_id"] != self.family_id:
            raise Conflict("no such entry")
        if cur["head_rev"] != expected_rev:
            raise Conflict("entry moved")
        f = {k: cur.get(k) for k in REV_FIELDS}
        f.update(changes)
        f = _defaults(f)
        new_rev = expected_rev + 1
        self._insert_rev(entry_id, new_rev, f)
        moved = self.conn.execute("UPDATE entries SET head_rev=? WHERE id=? AND head_rev=?",
                                  (new_rev, entry_id, expected_rev)).rowcount
        if moved != 1:
            raise Conflict("entry moved")
        self._merge_item(entry_id, expected_rev, new_rev)
        return new_rev

    def restore(self, entry_id: int, expected_rev: int, old_rev: int) -> int:
        old = revision(self.conn, entry_id, old_rev)
        return self.revise(entry_id, expected_rev, {k: old.get(k) for k in REV_FIELDS})

    def retract(self, entry_id: int, expected_rev: int) -> int:
        return self.revise(entry_id, expected_rev, {"status": "retracted"})

    def _merge_item(self, entry_id: int, before: int, after: int):
        for it in self.items:
            if it["entry"] == entry_id:
                it["after"] = after
                return
        self.items.append({"entry": entry_id, "before": before, "after": after})

    def finish(self, summary: str) -> int | None:
        if not self.items:
            self.conn.execute("DELETE FROM changesets WHERE id=?", (self.id,))  # nothing changed, nothing to undo
            return None
        self.conn.execute("UPDATE changesets SET summary=?, items=? WHERE id=?", (summary[:300], j(self.items), self.id))
        return self.id


def _defaults(f: dict) -> dict:
    out = dict(f)
    out.setdefault("status", "active")
    out["certainty"] = out.get("certainty") or "sure"
    out["precision"] = out.get("precision") or ("undated" if not out.get("date_start") else "day")
    if not out.get("date_start"):
        out["date_start"] = out["date_end"] = None
        out["precision"] = "undated"
        if out["certainty"] == "sure" and out.get("kind") not in {"doctor_question"}:
            out["certainty"] = "unresolved"
    elif out.get("certainty") == "unresolved":
        out["certainty"] = "sure"
    out["date_end"] = out.get("date_end") or out.get("date_start")
    out["scope"] = out.get("scope") or "event"
    out["duration_approx"] = 1 if out.get("duration_approx") else 0
    out["confirmed"] = 0 if out.get("confirmed") == 0 else 1
    out["words"] = out.get("words") or ""
    out["sources"] = out.get("sources") or []
    out["tags"] = out.get("tags") or []
    out["time_flags"] = out.get("time_flags") or []
    return out


# --------------------------------------------------------------------- undo

def last_undoable(conn, family_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM changesets WHERE family_id=? AND kind IN ('turn','answer','edit','seed') "
                        "AND reverted_by IS NULL ORDER BY id DESC LIMIT 1", (family_id,)).fetchone()


def undo(conn, family_id: int, now: datetime, turn_id: int | None = None) -> dict:
    cs = last_undoable(conn, family_id)
    if cs is None or cs["kind"] == "seed":
        return {"result": "empty"}
    if now - parse_iso(cs["created_at"]) > UNDO_WINDOW:
        return {"result": "too_old", "changeset": cs["id"]}
    new = Changeset(conn, family_id, "undo", now, turn_id=turn_id, reverts_id=cs["id"])
    restored, skipped = [], []
    for it in unj(cs["items"], []):
        cur = current(conn, it["entry"])
        if cur is None:
            skipped.append(it["entry"])
            continue
        if cur["head_rev"] != it["after"]:
            # moved since, but back to the same content (an undo restored it): still safe to take back
            after_rev = revision(conn, it["entry"], it["after"])
            if any(cur.get(k) != after_rev.get(k) for k in REV_FIELDS):
                skipped.append(it["entry"])
                continue
        before_state = revision(conn, it["entry"], it["before"]) if it["before"] else None
        after_state = cur
        if it["before"] is None:
            new.retract(it["entry"], cur["head_rev"])
        else:
            new.restore(it["entry"], cur["head_rev"], it["before"])
        restored.append({"entry": it["entry"], "before": before_state, "after": after_state})
    supersede_for_entries(conn, family_id, [it["entry"] for it in unj(cs["items"], [])], now)
    cs_id = new.finish("undo " + cs["summary"])
    if cs_id:
        conn.execute("UPDATE changesets SET reverted_by=? WHERE id=?", (cs_id, cs["id"]))
    return {"result": "done" if restored else "moved", "restored": restored, "skipped": skipped,
            "summary": cs["summary"], "kind": cs["kind"]}


# ---------------------------------------------------------------- questions

def open_question(conn, family_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM pending_questions WHERE family_id=? AND status='open'", (family_id,)).fetchone()


def ask(conn, family_id: int, kind: str, prompt: str, options: list[dict], payload: dict, now: datetime,
        entry_id: int | None = None, entry_rev: int | None = None) -> tuple[int, bool]:
    """Options: [{id, label}] in order; numbers are assigned here. Returns (id, opened now)."""
    opts = [{"id": o["id"], "n": i + 1, "label": o["label"]} for i, o in enumerate(options)]
    is_open = open_question(conn, family_id) is None
    cur = conn.execute(
        "INSERT INTO pending_questions (family_id, kind, status, prompt, options, payload, entry_id, entry_rev, created_at, opened_at, expires_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (family_id, kind, "open" if is_open else "queued", prompt, j(opts), j(payload), entry_id, entry_rev, iso(now),
         iso(now) if is_open else None, iso(now + QUESTION_TTL) if is_open else None))
    return cur.lastrowid, is_open


def set_asked_message(conn, qid: int, message_id: int):
    conn.execute("UPDATE pending_questions SET asked_message_id=? WHERE id=?", (message_id, qid))


def close_question(conn, qid: int, status: str, now: datetime):
    conn.execute("UPDATE pending_questions SET status=?, answered_at=? WHERE id=?", (status, iso(now), qid))


def promote_next(conn, family_id: int, now: datetime) -> sqlite3.Row | None:
    if open_question(conn, family_id) is not None:
        return None
    nxt = conn.execute("SELECT * FROM pending_questions WHERE family_id=? AND status='queued' ORDER BY id LIMIT 1",
                       (family_id,)).fetchone()
    if nxt is None:
        return None
    if nxt["entry_id"]:
        cur = current(conn, nxt["entry_id"])
        if cur is None or cur["head_rev"] != nxt["entry_rev"] or cur["status"] != "active":
            close_question(conn, nxt["id"], "superseded", now)
            return promote_next(conn, family_id, now)
    conn.execute("UPDATE pending_questions SET status='open', opened_at=?, expires_at=? WHERE id=?",
                 (iso(now), iso(now + QUESTION_TTL), nxt["id"]))
    return conn.execute("SELECT * FROM pending_questions WHERE id=?", (nxt["id"],)).fetchone()


def expire_open(conn, family_id: int, now: datetime) -> bool:
    q = open_question(conn, family_id)
    if q is not None and q["expires_at"] and parse_iso(q["expires_at"]) < now:
        close_question(conn, q["id"], "expired", now)  # changes nothing: undated stays undated
        return True
    return False


def supersede_for_entries(conn, family_id: int, entry_ids: list[int], now: datetime):
    if not entry_ids:
        return
    conn.execute("UPDATE pending_questions SET status='superseded', answered_at=? WHERE family_id=? AND status IN ('open','queued') "
                 "AND entry_id IN (%s)" % ",".join("?" * len(entry_ids)), [iso(now), family_id] + list(entry_ids))


# ------------------------------------------------------------------ targets

COUNTABLE = {"seizure", "fall"}
TIMED = {"seizure", "sleep", "mood_behavior", "fall", "note"}


def last_changeset_entries(conn, family_id: int, now: datetime) -> list[int]:
    cs = conn.execute("SELECT * FROM changesets WHERE family_id=? AND kind IN ('turn','answer','edit') "
                      "AND reverted_by IS NULL ORDER BY id DESC LIMIT 1", (family_id,)).fetchone()
    if cs is None or now - parse_iso(cs["created_at"]) > UNDO_WINDOW:
        return []
    return [it["entry"] for it in unj(cs["items"], [])]


def find_targets(conn, family_id: int, selector: dict, changes: dict, today: str, now: datetime) -> list[dict]:
    """Entries a correction or removal could mean, best first. One result is a sufficient match."""
    kind = selector.get("kind")
    date = selector.get("date")
    part = selector.get("part")
    pool = active_entries(conn, family_id)
    pool = [e for e in pool if not (e["kind"] == "seizure" and e.get("count_min") == 0 and "kind" in changes)]
    if "count" in changes:
        pool = [e for e in pool if e["kind"] in COUNTABLE and e.get("count_min") != 0]
    if "duration" in changes:
        pool = [e for e in pool if e["kind"] in TIMED]
    if kind:
        pool = [e for e in pool if e["kind"] == kind]
    if date:
        pool = [e for e in pool if e["date_start"] and e["date_start"] <= date <= (e["date_end"] or e["date_start"])]
    if part:
        pool = [e for e in pool if e.get("part") == part]
    if not (date or part):
        recent = last_changeset_entries(conn, family_id, now)
        in_last = [e for e in pool if e["entry_id"] in recent]
        if in_last:
            return in_last
    if not (kind or date or part):
        pool = [e for e in pool if e["date_start"] and e["date_start"] >= _minus(today, 1)]
    elif not date:
        recent_days = [e for e in pool if e["date_start"] and e["date_start"] >= _minus(today, 7)]
        pool = recent_days or pool
    return pool


def _minus(day: str, n: int) -> str:
    from datetime import date as _d
    return (_d.fromisoformat(day) - timedelta(days=n)).isoformat()
