"""A text about a seizure already saved that day is not counted as a new one until she says so."""
from conftest import Chat


def _sure(c):
    return [e for e in c.entries() if e["kind"] == "seizure" and e.get("count_min") != 0 and e.get("certainty") != "unsure"]


def test_aura_before_the_seizure_asks_instead_of_counting(db):
    c = Chat(db)
    c.say("he had a seizure at lunch, about 30 seconds")
    out = c.say("aura before the seizure, he said his tummy felt funny")
    assert len(_sure(c)) == 1
    assert c.open_q() is not None and "that one, or another one" in out[-1]


def test_that_one_keeps_her_words_as_a_note(db):
    c = Chat(db)
    c.say("he had a seizure at lunch, about 30 seconds")
    c.say("he was so sleepy for an hour after the seizure")
    c.say("1")
    assert len(_sure(c)) == 1 and c.open_q() is None
    notes = [e for e in c.entries() if e["kind"] == "note"]
    assert [e["words"] for e in notes] == ["he was so sleepy for an hour after the seizure"]


def test_another_one_counts_it_without_the_after_length(db):
    c = Chat(db)
    c.say("he had a seizure at lunch, about 30 seconds")
    c.say("he was so sleepy for an hour after the seizure")
    c.say("2")
    sure = _sure(c)
    assert len(sure) == 2
    late = next(e for e in sure if "sleepy" in e["words"])
    assert late.get("duration_text") is None and late.get("duration_s") is None


def test_first_report_of_the_day_is_still_counted(db):
    c = Chat(db)
    c.say("aura then a seizure this morning, about a minute")
    assert len(_sure(c)) == 1 and c.open_q() is None


def test_a_plainly_new_seizure_is_not_questioned(db):
    c = Chat(db)
    c.say("he had a seizure at lunch")
    c.say("another seizure after the seizure at lunch, about a minute")
    assert len(_sure(c)) == 2 and c.open_q() is None


def test_her_question_about_a_saved_seizure_is_not_a_second_one(db):
    c = Chat(db)
    c.say("seizure at 9am, he was staring for 30 sec. was that a focal seizure?")
    assert len(_sure(c)) == 1
