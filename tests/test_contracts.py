"""Checks that the pieces fit: the packaged model, the label contract, locks, one worker, restarts."""
import json
import os
import threading
from datetime import timedelta
from pathlib import Path

import pytest

from conftest import TZ, Chat, T0
from florence import cues, ingest, onepager, reader, record, turns
from florence.db import DB
from florence.textutil import MAX_BODY

MODEL_DIR = Path(__file__).resolve().parent.parent / "florence" / "model"


def test_packaged_model_loads_and_is_used():
    """Fails, not skips, when the shipped model is missing: a rules-only demo must be a choice."""
    if os.environ.get("FLORENCE_ALLOW_RULES_ONLY") == "1":
        pytest.skip("rules-only run requested")
    reader.set_model(None)
    reader._model_tried = False  # noqa: SLF001
    m = reader.get_model()
    assert m is not None, f"no model loaded from {MODEL_DIR}"
    out = reader.read_turn([{"id": 1, "body": "he had a seizure at lunch", "anchor_at": T0, "time_source": "phone"}], TZ)
    assert out["model"] is True and "+model:" in out["version"]
    assert out["clauses"][0]["model"]["kind"] == "seizure"
    reader.set_model(None)


def test_label_contract_matches_the_reader():
    labels = json.loads((MODEL_DIR / "labels.json").read_text())
    assert labels["kind"] == cues.KINDS
    assert labels["status"] == cues.STATUSES
    assert labels["intent"] == cues.INTENTS


def test_reader_items_use_record_kinds(rules_chat):
    """The reader's med_statement is stored as med; none is never stored."""
    rules_chat.say("neuro upped his keppra to 500mg twice a day starting today")
    rules_chat.say("ok")
    kinds = {e["kind"] for e in rules_chat.entries()}
    assert "med" in kinds and "med_statement" not in kinds and "none" not in kinds


def test_correction_inside_one_burst(chat):
    """Two texts a second apart become one turn; the correction finds the entry the first text proposed."""
    fam = chat.fam
    now = chat.now + timedelta(minutes=1)
    ingest.ingest(chat.db, fam, "b1", "2 seizures this morning", now=now, anchor_override=now)
    ingest.ingest(chat.db, fam, "b2", "actually 3", now=now + timedelta(seconds=1), anchor_override=now + timedelta(seconds=1))
    ingest.flush(chat.db, chat.fid, now=now + timedelta(seconds=4))
    turns_made = chat.db.q("SELECT id FROM turns WHERE family_id=?", (chat.fid,))
    assert len(turns_made) == 1
    es = chat.entries("seizure")
    assert len(es) == 1
    assert (es[0]["count_min"], es[0]["count_max"]) == (3, 3)
    hist = record.history(chat.db.conn, es[0]["entry_id"])
    assert len(hist) >= 2  # the first reading is kept as a revision
    msgs = {s["m"] for h in hist for s in (h.get("sources") or [])}
    assert len(msgs) == 2  # both texts are cited


def test_model_reading_holds_no_db_lock(db, monkeypatch):
    """Reading (where the model runs) must not block the request threads."""
    reader.set_model(None)
    c = Chat(db)
    seen = []
    real = turns.read_turn

    def probe(got):
        ok = db.lock.acquire(timeout=1)
        got.append(ok)
        if ok:
            db.lock.release()  # an RLock is released by the thread that took it

    def spy(*a, **kw):
        got = []
        t = threading.Thread(target=probe, args=(got,))
        t.start()
        t.join()
        seen.append(bool(got and got[0]))
        return real(*a, **kw)

    monkeypatch.setattr(turns, "read_turn", spy)
    c.say("he had a seizure at lunch")
    assert seen and seen[0] is True
    assert len(c.entries("seizure")) == 1


def test_long_text_is_refused_not_cut(rules_chat):
    body = "he had a seizure at lunch. " * (MAX_BODY // 27 + 2) + "actually that wasn't a seizure"
    with pytest.raises(ingest.Refused) as e:
        ingest.ingest(rules_chat.db, rules_chat.fam, "long", body, now=rules_chat.now)
    assert e.value.code == "too_long"
    assert rules_chat.entries() == []


def test_second_worker_on_the_same_db_is_refused(tmp_path):
    from florence.main import _claim_worker
    path = str(tmp_path / "w.db")
    first = _claim_worker(path)
    try:
        with pytest.raises(RuntimeError):
            _claim_worker(path)
    finally:
        first.close()
    _claim_worker(path).close()  # free again once the first holder is gone


def test_restart_keeps_messages_entries_and_sources(tmp_path):
    reader.set_model(None)
    path = str(tmp_path / "r.db")
    d = DB(path)
    c = Chat(d)
    c.say("he had 2 seizures at breakfast, about a minute each")
    before = record.active_entries(d.conn, c.fid)
    d.close()
    d2 = DB(path)
    after = record.active_entries(d2.conn, c.fid)
    assert [(e["kind"], e["count_min"], e["date_start"], e["words"]) for e in after] == \
           [(e["kind"], e["count_min"], e["date_start"], e["words"]) for e in before]
    assert after[0]["sources"] and after[0]["sources"][0]["text"]
    fam = d2.q1("SELECT * FROM families WHERE id=?", (c.fid,))
    page = onepager.build(d2.conn, fam, c.now)
    assert page["totals"]
    d2.close()


def test_a_turn_cut_off_mid_processing_runs_once_after_restart(tmp_path):
    reader.set_model(None)
    path = str(tmp_path / "c.db")
    d = DB(path)
    c = Chat(d)
    now = c.now + timedelta(minutes=1)
    ingest.ingest(d, c.fam, "x1", "fell at the park this afternoon", now=now, anchor_override=now)
    ingest.gather(d, c.fid, force=True, now=now)
    d.conn.execute("UPDATE turns SET state='processing'")  # the process died here
    d.close()
    d2 = DB(path)
    assert ingest.recover(d2) == 1
    ingest.work_once(d2, c.fid, now=now)
    ingest.work_once(d2, c.fid, now=now)
    assert len(record.active_entries(d2.conn, c.fid, ["fall"])) == 1
    d2.close()


def test_notes_about_someone_else_stay_off_the_visit_page(rules_chat):
    rules_chat.say("his little sister had a seizure the other day")
    fam = rules_chat.fam
    page = onepager.build(rules_chat.db.conn, fam, rules_chat.now)
    flat = json.dumps(page)
    assert "sister" not in flat
