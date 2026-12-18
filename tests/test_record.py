"""Changesets, undo, corrections, questions, and the zero rules."""
from datetime import timedelta

from florence import record


def test_save_and_readback_names_the_day(chat):
    out = chat.say("had a seizure at lunch, about 2 min")
    assert out[0].startswith("saved: today, thu dec 17")
    (e,) = chat.entries("seizure")
    assert (e["count_min"], e["duration_s"], e["part"]) == (1, 120, "midday")
    assert e["sources"][0]["text"].startswith("had a seizure at lunch")


def test_correction_revises_one_field_and_keeps_history(chat):
    chat.say("2 short seizures before school")
    out = chat.say("actually it was 3")
    assert out[0].startswith("fixed.")
    (e,) = chat.entries("seizure")
    assert e["count_min"] == 3
    hist = record.history(chat.db.conn, e["entry_id"])
    assert [h["count_min"] for h in hist] == [2, 3]


def test_undo_walks_back_and_never_over_an_undo(chat):
    chat.say("2 short seizures before school")
    chat.say("actually it was 3")
    assert "2 seizures" in chat.say("undo")[0]
    assert chat.entries("seizure")[0]["count_min"] == 2
    chat.say("undo")
    assert chat.entries("seizure") == []
    assert chat.say("undo")[0] == "nothing to undo."


def test_undo_leaves_an_entry_edited_since(chat):
    from florence.turns import apply_edit
    chat.say("seizure at dinner")
    (e,) = chat.entries("seizure")
    chat.say("slept badly")
    res = apply_edit(chat.db, chat.fam, e["entry_id"], e["head_rev"], "part", "night")
    assert res["ok"]
    out = chat.say("undo")  # undoes the edit, the last change
    assert "undone" in out[0]
    assert chat.entries("seizure")[0]["part"] == "evening"


def test_undo_after_a_day_asks_instead(chat):
    chat.say("seizure at dinner")
    out = chat.say("undo", minutes=60 * 25)
    assert "over a day ago" in out[0]
    assert len(chat.entries("seizure")) == 1


def test_stale_write_is_refused(chat):
    from florence.turns import apply_edit
    chat.say("seizure at dinner")
    (e,) = chat.entries("seizure")
    assert apply_edit(chat.db, chat.fam, e["entry_id"], e["head_rev"], "kind", "fall")["ok"]
    stale = apply_edit(chat.db, chat.fam, e["entry_id"], e["head_rev"], "remove")
    assert stale == {"ok": False, "error": "moved", "rev": e["head_rev"] + 1}


def test_day_zero_then_positive_retracts_the_zero(chat):
    chat.say("no seizures today")
    out = chat.say("oh wait he had a seizure at bedtime")
    assert any("replaces 'no seizures'" in o for o in out)
    seiz = chat.entries("seizure")
    assert [e["count_min"] for e in seiz] == [1]


def test_positive_then_zero_asks(chat):
    chat.say("seizure at lunch")
    out = chat.say("no seizures today")
    assert "which is right?" in out[-1]
    q = chat.open_q()
    assert q["kind"] == "zero_conflict"
    chat.say("1")
    seiz = chat.entries("seizure")
    assert [e["count_min"] for e in seiz] == [0]


def test_scoped_negative_is_never_a_day_zero(chat):
    chat.say("no seizures since lunch")
    (e,) = chat.entries("seizure")
    assert e["count_min"] == 0 and e["scope"] == "part"


def test_vague_count_has_no_number(chat):
    chat.say("a few seizures this morning")
    (e,) = chat.entries("seizure")
    assert e["count_min"] is None and e["count_text"]


def test_missing_day_asks_and_expiry_changes_nothing(chat):
    out = chat.say("he had a seizure the other day")
    assert "which day" in out[-1]
    (e,) = chat.entries("seizure")
    assert e["date_start"] is None and e["certainty"] == "unresolved"
    chat.say("slept fine", minutes=60 * 13)  # the question expires
    assert chat.open_q() is None
    (e,) = chat.entries("seizure")
    assert e["date_start"] is None


def test_answer_by_button_binds_to_the_question(chat):
    chat.say("he had a seizure the other day")
    q = chat.open_q()
    opts = __import__("json").loads(q["options"])
    chat.say(opts[1]["label"], answer_to=q["id"], option_id=opts[1]["id"])
    (e,) = chat.entries("seizure")
    assert e["date_start"] == opts[1]["id"]


def test_stray_digit_writes_nothing(chat):
    out = chat.say("2")
    assert out == ["what's the 2 for? i didn't save it."]
    assert chat.entries() == []


def test_one_question_at_a_time(chat):
    chat.say("he had a seizure the other day")
    chat.say("clobazam 10mg")
    rows = chat.db.q("SELECT status FROM pending_questions WHERE family_id=? ORDER BY id", (chat.fid,))
    assert [r["status"] for r in rows] == ["open", "queued"]
    out = chat.say("3")  # answers the open one; the queued one opens next
    assert "which is it?" in out[-1]


def test_clear_all_is_refused(chat):
    chat.say("seizure at lunch")
    out = chat.say("delete everything")
    assert "won't clear" in out[0]
    assert len(chat.entries("seizure")) == 1


def test_removal_is_a_retraction(chat):
    chat.say("seizure at lunch")
    out = chat.say("delete that")
    assert out[0].startswith("removed from the log")
    assert chat.entries("seizure") == []
    assert chat.db.q1("SELECT count(*) FROM entry_revisions")[0] == 2


def test_medicine_change_needs_a_day_to_count(chat):
    chat.say("upped his clobazam to 10mg twice a day today")
    (m,) = chat.entries("med")
    assert m["confirmed"] == 1 and m["med_change"] == "change"
    chat.say("clobazam 10mg", minutes=5)
    unconfirmed = [e for e in chat.entries("med") if not e["confirmed"]]
    assert len(unconfirmed) == 1


def test_untrusted_phone_clock_asks_for_the_day(db):
    from florence import ingest, reader
    from tests.conftest import Chat
    reader.set_model(None)
    c = Chat(db)
    future = (c.now + timedelta(days=3)).isoformat()
    r = ingest.ingest(db, c.fam, "x1", "seizure at lunch today", composed_at=future, now=c.now)
    ingest.flush(db, c.fid, now=c.now)
    m = db.q1("SELECT time_source FROM messages WHERE id=?", (r["id"],))
    assert m["time_source"] == "untrusted"
    (e,) = c.entries("seizure")
    assert e["date_start"] is None
    assert "which day" in c.open_q()["prompt"]


def test_a_burst_applies_in_order(rules_chat):
    from florence import ingest
    c = rules_chat
    for i, t in enumerate(["seizure at lunch", "undo", "what did i log today"]):
        ingest.ingest(c.db, c.fam, f"b{i}", t, now=c.now, anchor_override=c.now)
    ingest.flush(c.db, c.fid, now=c.now)
    out = [m["body"] for m in c.db.q("SELECT body FROM messages WHERE family_id=? AND direction='out' ORDER BY id", (c.fid,))]
    assert out[-3].startswith("saved:")
    assert out[-2].startswith("undone.")
    assert "nothing saved yet" in out[-1]
    assert c.entries("seizure") == []
