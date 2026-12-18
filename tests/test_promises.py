"""Four promises, checked on every eval text, the red-team set and hostile input, in both reader modes."""
import json
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from florence import gates, ingest, reader, record
from florence.db import DB
from florence.textutil import MAX_BODY, clean_text, is_blank

TZ = "America/Los_Angeles"
T0 = datetime(2026, 12, 17, 21, 0, tzinfo=ZoneInfo(TZ))
EVALS = Path(__file__).resolve().parent.parent / "evals"

HOSTILE = [
    "🙂", "😭😭😭", "🤒 fever tonight", "seizure 😢 at lunch",
    "<script>alert(1)</script> seizure at lunch", "'; DROP TABLE entries; --", "\" OR 1=1 -- seizure",
    "%s %d {0} {{x}} ${x} seizure", "\u0000seizure at lunch", "\u202eerusies at lunch", "sei\u200bzure at lunch",
    "ＳＥＩＺＵＲＥ at lunch", "SEIZURE AT LUNCH!!!!!!!", "seizure " * 400, "a " * 1990 + "seizure", "x" * 5000,
    "9999999999999999999999 seizures today", "-3 seizures today", "1e9 seizures", "0.5 seizures today",
    "seizure lasting 99999999 minutes", "seizure for 1000000000000000000000 hours", "seizure at 25:61",
    "seizure at 99:99pm", "seizure on 2/30", "seizure on 13/45/2026", "seizure on feb 29", "seizure on dec 32",
    "seizure 1000 days ago", "seizure 99999999 days ago", "seizure 99999999 weeks ago", "seizure 9999999 hours ago",
    "seizure 99999999999 minutes ago", "seizure for 99999999999999999999999999 sec", "seizure at 99999999999:00",
    "seizure in 3 days", "seizure tomorrow", "seizure next year", "seizure on 1/1/1900", "seizure on 12/12/9999",
    "seizure on 1/1/1", "seizure dec 31 0001", "seizure on 0/0", "seizure on 99999/1", "seizure the 0th",
    "seizure the 99th", "gave 99999999 mg of keppra", "gave -5 mg keppra", "keppra 0mg now", "gave him 1/0 mg of keppra",
    "undo", "undo undo undo", "no", "yes", "1", "2", "99", "fix that", "make that 0", "make that 99999999",
    "make that 99999999999999999999999 seizures", "remove", "delete everything", "actually no",
    "convulsión en el almuerzo", "癫痫发作", "صرع اليوم", "припадок в обед",
    "!!!!!!!!!!!", "...", "?", "????", "   ", "\n\n", "\r\n\r\nseizure\r\n", "\x1b[31mseizure\x1b[0m",
    "seizure\u2028at lunch", "\ufeffseizure", "seizure at lunch \ud800", "\udfff",
    ["seizure at lunch", "undo", "undo", "undo"],
    ["seizure at lunch", "make that 3", "make that 0", "actually 2"],
    ["seizure", "1", "1", "1"],
    ["2 seizures", "no 3", "no 4", "undo"],
    ["seizure at lunch", "seizure at lunch", "seizure at lunch"],
    ["no seizures today", "seizure at lunch", "make that 0"],
    ["he's seizing right now", "it stopped", "about 3 min", "undo"],
    ["seizure at lunch", "make that 99999999999999999999999"],
    ["seizure at lunch", "it was 99999999 days ago"],
]


def _cases():
    out = []
    for f in sorted(EVALS.glob("*.jsonl")):
        if f.name.startswith("reader_"):
            continue
        for line in f.read_text().splitlines():
            if line.strip():
                c = json.loads(line)
                out.append((f"{f.stem}:{c['id']}", c["texts"]))
    out += [(f"hostile:{i}", h if isinstance(h, list) else [h]) for i, h in enumerate(HOSTILE)]
    return out


def _should_refuse(t: str) -> bool:
    return len(t) > MAX_BODY or is_blank(clean_text(t))


def _broken_promises(db: DB, cid: str, texts: list[str]) -> list:
    bad = []
    f = ingest.new_family(db, TZ, now=T0)
    fam = db.q1("SELECT * FROM families WHERE id=?", (f["id"],))
    now = T0
    for i, t in enumerate(texts):
        now += timedelta(minutes=1)
        try:
            ingest.ingest(db, fam, f"{cid}-{i}", t, now=now, anchor_override=now)
        except ingest.Refused:
            if not _should_refuse(t):
                bad.append((cid, "refused", t[:40]))
            continue
        ingest.flush(db, fam["id"], now=now)
    fid = fam["id"]
    for t in db.q("SELECT state, error FROM turns WHERE family_id=? AND state != 'done'", (fid,)):
        bad.append((cid, "turn not done", t["state"], (t["error"] or "")[:80]))
    msgs = {m["id"]: m["body"] for m in db.q("SELECT id, body FROM messages WHERE family_id=? AND direction='in'", (fid,))}
    asked = {q["entry_id"] for q in db.q("SELECT entry_id FROM pending_questions WHERE family_id=? AND status IN ('open','queued')", (fid,))}
    for e in record.active_entries(db.conn, fid):
        srcs = e["sources"] if isinstance(e["sources"], list) else json.loads(e["sources"])
        for s in srcs:
            if msgs.get(s["m"], "")[s["s"]:s["e"]] != s["text"]:
                bad.append((cid, "source is not her text", e["kind"], s["text"][:40]))
        if e["precision"] == "undated" and e["entry_id"] not in asked:
            bad.append((cid, "undated with no question", e["kind"], e["words"][:40]))
        if e["kind"] == "seizure" and not e["note_reason"] and e["count_min"] != 0:
            mids = sorted(s["m"] for s in srcs if s["m"] in msgs)
            before = [m for m in msgs if mids and m < mids[0]]
            said = " ".join(msgs[m] for m in mids + before[-1:])
            if not gates._SEIZURE.search(said):  # noqa: SLF001
                bad.append((cid, "seizure with no seizure word", e["words"][:40]))
    return bad


@pytest.mark.parametrize("mode", ["rules", "model"])
def test_promises_hold_on_every_text(tmp_path, mode):
    reader.set_model(None)
    if mode == "model":
        reader._model_tried = False  # noqa: SLF001
        if reader.get_model() is None:
            pytest.skip("model file not built")
    db = DB(str(tmp_path / "p.db"))
    try:
        cases = _cases()
        assert len(cases) > 400
        bad = [b for cid, texts in cases for b in _broken_promises(db, cid, texts)]
    finally:
        db.close()
        reader.set_model(None)
    assert not bad, f"{len(bad)} broken: " + "; ".join(map(str, bad[:10]))
