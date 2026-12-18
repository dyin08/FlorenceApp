"""Seed a family by running six weeks of Dana's texts through the real pipeline,
each on the clock of the evening it was sent."""
from __future__ import annotations

import json
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from . import ingest, record, reply
from .db import DB, clock, iso, j
from .timeparse import effective_day

REPLAY = Path(__file__).resolve().parent.parent / "replay" / "dana_6_weeks.jsonl"


def load_script(path: Path = REPLAY) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def seed_family(db: DB, family_id: int, script: list[dict] | None = None, now: datetime | None = None,
                visit_in_days: int = 1) -> dict:
    """Runs the script relative to today in the family's zone. Returns {turns, last_at}."""
    script = script or load_script()
    real_now = now or clock.now()
    with db.lock:  # the worker waits, so it never files a seeded text on the real clock
        fam = db.q1("SELECT * FROM families WHERE id=?", (family_id,))
        tz = ZoneInfo(fam["tz"])
        today, _ = effective_day(real_now, fam["tz"], fam["day_boundary"])
        first = script[0]
        t0 = _at(today, first, tz) - timedelta(minutes=5)
        text = reply.FIRST_TEXT.format(parent=fam["parent_name"].lower(), child=fam["child_name"].lower())
        with db.tx() as conn:
            conn.execute("INSERT INTO messages (family_id, direction, client_id, body_raw, body, received_at, anchor_at, time_source, meta) "
                         "VALUES (?,?,?,?,?,?,?,?,?)", (family_id, "out", "hello", text, text, iso(t0), iso(t0), "server", j({"kind": "hello"})))
        last = t0
        for i, line in enumerate(script):
            at = _at(today, line, tz)
            if at >= real_now:
                break
            ingest.ingest(db, fam, f"seed-{i}", line["text"], anchor_override=at, now=at)
            ingest.flush(db, family_id, now=at)
            last = at
        with db.tx() as conn:
            conn.execute("UPDATE changesets SET kind='seed' WHERE family_id=? AND kind IN ('turn','answer','edit')", (family_id,))
            conn.execute("UPDATE pending_questions SET status='expired', answered_at=? WHERE family_id=? AND status IN ('open','queued')",
                         (iso(last), family_id))
            visit = today + timedelta(days=visit_in_days)
            conn.execute("UPDATE families SET visit_date=?, visit_text=? WHERE id=?", (visit.isoformat(), "seeded", family_id))
            hello = ("this log has six weeks of made-up texts from dana about sam, so you can see the visit page. "
                     "text anything new and it files the same way.")
            n = conn.execute("SELECT count(*) FROM messages WHERE family_id=?", (family_id,)).fetchone()[0]
            conn.execute("INSERT INTO messages (family_id, direction, client_id, body_raw, body, received_at, anchor_at, time_source, meta) "
                         "VALUES (?,?,?,?,?,?,?,?,?)", (family_id, "out", f"seeded-{n}", hello, hello, iso(real_now), iso(real_now),
                                                        "server", j({"kind": "hello"})))
    return {"last_at": last}


def _at(today, line: dict, tz: ZoneInfo) -> datetime:
    hh, mm = map(int, line["at"].split(":"))
    d = today + timedelta(days=int(line["day"]))
    return datetime.combine(d, time(hh, mm), tzinfo=tz)


if __name__ == "__main__":
    import sys
    db = DB()
    f = ingest.new_family(db, sys.argv[1] if len(sys.argv) > 1 else "America/New_York", greet=False)
    seed_family(db, f["id"])
    print(f"/f/{f['token']}")
    _ = record
