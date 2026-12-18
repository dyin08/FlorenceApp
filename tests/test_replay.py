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
    assert "left out" in c["note"]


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
    assert g["Longest"].startswith('"about 6 min" (Dec 1), ') and g["Longest"].endswith("with no length")


def test_questions_are_her_words(page):
    qs = [q["said"] for q in page["p"]["questions"]]
    assert len(qs) == 2 and all(q.startswith("ask the neuro") for q in qs)


def test_no_open_questions_after_seed(page):
    assert record.open_question(page["db"].conn, page["fam"]["id"]) is None


def test_trend_never_turns_a_blank_day_into_zero(page):
    weeks = page["p"]["trend"]["weeks"]
    cells = [c for w in weeks for c in w["cells"]]
    assert len(weeks) == 4 and len(cells) == 28
    for c in cells:
        if c["state"] in {"no_info", "before"}:
            assert c["n"] == ""
        if c["state"] == "said_none":
            assert c["n"] == "0"
        if c["state"] == "reported":
            assert c["n"] not in {"", "0"}
    assert sum(1 for c in cells if c["today"]) == 1 and cells[-1]["today"]


def test_week_totals_add_up_to_the_window(page):
    t = page["p"]["totals"]
    lo = sum(int(w["count"].split(" ")[0]) for w in page["p"]["trend"]["weeks"])
    assert t["straddle"] or lo == t["lo"]


def test_last_seizure_names_a_day_and_its_texts(page):
    g = {x["label"]: x for x in page["p"]["glance"]}
    last = g["Last seizure"]
    assert last["value"] == "none reported" or ("(" in last["value"] and last["src"])


def test_longest_names_the_longest_length_given(page):
    g = {x["label"]: x for x in page["p"]["glance"]}
    assert g["Longest"]["src"] and "Days with 3 or more" not in g  # no day in the seed reaches 3 for sure


def test_a_bound_under_five_minutes_is_not_long():
    from florence.onepager import long_seizures
    es = [{"duration_s": None, "duration_max_s": 300, "duration_bound": "max", "duration_text": "under 5 min"},
          {"duration_s": None, "duration_max_s": None, "duration_bound": "min", "duration_text": "over 5 min"},
          {"duration_s": 120, "duration_max_s": 400, "duration_bound": None, "duration_text": "2-7 min"}]
    long, unknown = long_seizures(es)
    assert long == [es[1]] and unknown == 0


def test_time_of_day_keeps_unsaid_times():
    from florence.onepager import time_of_day
    es = [{"time_local": "07:30"}, {"part": "morning"}, {"tags": ["asleep"], "part": "night"}, {}, {"time_local": "22:00"}]
    assert time_of_day(es) == "asleep 1, morning 2, night 1, not given 1"


def test_thirteen_weeks_leave_out_weeks_before_the_first_text(page):
    from florence import onepager
    p13 = onepager.build(page["db"].conn, page["fam"], NOW, window_days=91)
    weeks = p13["trend"]["weeks"]
    assert 4 < len(weeks) < 13 and p13["trend"]["starts"]
    assert all(w["count"] == "" for w in weeks if w["info_n"] == 0)


def test_before_and_after_quotes_sleep_mood_and_eating(page):
    before, after = page["p"]["comparisons"][0]["sides"]
    said_after = [it["said"] for it in after["also"]]
    assert "sleepier since the increase" in said_after and all(it["src"] for it in after["also"])
    assert all(it["date"] for it in before["also"] + after["also"])


def test_described_as_groups_her_own_phrases():
    from florence.onepager import described
    es = [{"words": "one seizure before school, staring and eyes fluttering, few seconds"},
          {"words": "seizure this morning, staring"},
          {"words": "seizure at lunch, no shaking this time"},
          {"words": "2 short seizures after school"}]
    groups, none = described(es)
    assert {k: len(v) for k, v in groups.items()} == {"staring": 2, "eyes fluttering": 1}
    assert none == 2  # a phrase after "no" is not a description, and a blank is never filled in


def test_after_clause_is_her_words_and_skips_times_of_day():
    from florence.onepager import after_clause
    assert after_clause("seizure at dinner about a minute, he was wiped out after") == "he was wiped out after"
    assert after_clause("he was so sleepy for an hour after the seizure") == "he was so sleepy for an hour after the seizure"
    assert after_clause("2 short seizures after school") is None
    assert after_clause("today was ok, one short seizure after lunch maybe 20 sec") is None


def test_thirteen_weeks_show_what_came_after_a_seizure(page):
    p = onepager.build(page["db"].conn, page["fam"], NOW, window_days=91)
    line = next(g for g in p["glance"] if g["label"] == "After a seizure")
    assert '"he was wiped out after" (Nov 11)' in line["value"] and line["src"]


def test_seizure_rows_quote_the_same_day_without_repeating_themselves(page):
    rows = page["p"]["seizures"] + page["p"]["seizures_more"]
    dec2 = next(r for r in rows if r["date"] == "Dec 2")
    assert [o["said"] for o in dec2["same_day"]] == ["forgot his evening keppra"] and dec2["same_day"][0]["src"]
    for r in rows:
        assert all(o["said"].lower() not in r["said"].lower() for o in r["same_day"])


def test_also_mentioned_keeps_the_rest_reachable(page):
    sleep = next(o for o in page["p"]["other"] if o["label"] == "Sleep")
    assert 0 < len(sleep["quotes"]) <= 3 and sleep["more"] == sleep["n"] - len(sleep["quotes"])
    assert bool(sleep["more_src"]) == bool(sleep["more"])
    falls = next(o for o in page["p"]["other"] if o["label"] == "Falls")
    assert falls["quotes"][0]["corrected"] is True and falls["quotes"][0]["date"] == "Dec 10"


def test_described_as_skips_questions_denials_and_other_people():
    from florence.onepager import described
    for text in ("was that a focal seizure?", "dr said they are absence seizures", "absence of seizures for a week",
                 "stiff neck from sleeping", "his sister was shaking", "doesnt seem stiff", "isn't jerking anymore",
                 "hardly any shaking", "he stopped shaking", "limp from the fall"):
        groups, none = described([{"words": text}])
        assert groups == {} and none == 1, text
    groups, _ = described([{"words": "he went stiff and was shaking"}])
    assert set(groups) == {"stiff", "shaking"}


def test_after_clause_never_quotes_what_came_before_or_a_question():
    from florence.onepager import after_clause
    for text in ("after that he had a seizure at 5pm", "he had a seizure after it got hot", "after it started he was shaking",
                 "seizure after seizure all morning", "dr says after it he should rest", "what happens after?", "before and after",
                 "after the seizure he had another seizure"):
        assert after_clause(text) is None, text
    assert after_clause("after the seizure he was tired, confused, and sleepy") == "after the seizure he was tired, confused, and sleepy"
    assert after_clause("afterwards he slept 2 hours") == "afterwards he slept 2 hours"
