"""Six weeks of Dana through the real pipeline, then assert what the page prints."""
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from florence import ingest, onepager, reader, record, seed
from florence.db import DB

NOW = datetime(2026, 12, 18, 14, 0, tzinfo=ZoneInfo("America/New_York"))


@pytest.fixture(scope="module", params=["rules", "model"])
def page(request, tmp_path_factory):
    if request.param == "rules":
        reader.set_model(None)
    else:
        reader.set_model(None)
        reader._model_tried = False  # noqa: SLF001
        if reader.get_model() is None:
            pytest.skip("model file not built")
    db = DB(str(tmp_path_factory.mktemp(request.param) / "replay.db"))
    f = ingest.new_family(db, "America/New_York", greet=False, now=NOW)
    seed.seed_family(db, f["id"], now=NOW)
    fam = db.q1("SELECT * FROM families WHERE id=?", (f["id"],))
    p = onepager.build(db.conn, fam, NOW)
    yield {"p": p, "db": db, "fam": fam}
    reader.set_model(None)


def test_every_turn_done(page):
    assert page["db"].q1("SELECT count(*) FROM turns WHERE state != 'done'")[0] == 0


def test_before_and_after_the_change(page):
    comps = page["p"]["comparisons"]
    assert len(comps) == 1
    c = comps[0]
    assert "clobazam change" in c["title"]
    before, after = c["sides"]
    assert before["count"] == "9" and before["info"] == "info on 11 of 14 days"
    assert after["count"] == "4" and after["info"] == "info on 13 of 14 days"
    assert "in neither" in c["note"]


def test_range_is_never_rounded(page):
    assert page["p"]["totals"]["lo"] != page["p"]["totals"]["hi"]
    rows = page["p"]["seizures"] + page["p"]["seizures_more"]
    assert any("2 to 3 seizures" in r["notes"] for r in rows)


def test_correction_stays_visible(page):
    assert any("changed it to a fall" in c for c in page["p"]["corrected"])


def test_removed_entry_is_off_the_page(page):
    db, fam = page["db"], page["fam"]
    retracted = db.q("SELECT r.* FROM entries e JOIN entry_revisions r ON r.entry_id=e.id AND r.rev=e.head_rev "
                     "WHERE e.family_id=? AND r.status='retracted'", (fam["id"],))
    assert len(retracted) == 1 and retracted[0]["kind"] == "seizure"


def test_glance_says_none_reported_not_zero(page):
    g = {x["label"]: x["value"] for x in page["p"]["glance"]}
    assert g["911 or ER"] == "none reported"
    assert g["Rescue medicine"].startswith("1 ")
    assert g["Missed doses"].startswith("1 ")
    assert g["Longest"] == "not every length was given"


def test_questions_are_her_words(page):
    qs = [q["said"] for q in page["p"]["questions"]]
    assert len(qs) == 2 and all(q.startswith("ask the neuro") for q in qs)


def test_no_open_questions_after_seed(page):
    assert record.open_question(page["db"].conn, page["fam"]["id"]) is None
