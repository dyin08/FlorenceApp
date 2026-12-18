"""Setting the next neurology visit by text: read forward, no misdated note, no seizure counted."""
from datetime import datetime
from zoneinfo import ZoneInfo

from conftest import TZ, Chat


def _visit(c):
    f = c.fam
    return f["visit_date"], f["visit_text"]


def test_jan_5_sent_in_december_is_next_january(db):
    c = Chat(db)  # Thu Dec 17 2026
    out = c.say("his appointment is jan 5")
    assert _visit(c) == ("2027-01-05", "his appointment is jan 5")
    assert c.entries() == []
    assert c.open_q() is None
    assert out == ["saved: neurology visit tue jan 5. it shows on the visit page."]


def test_next_tuesday_sent_thursday_is_forward(db):
    c = Chat(db)
    out = c.say("neuro appt is next tuesday")
    assert _visit(c)[0] == "2026-12-22"
    assert c.entries() == []
    assert out == ["saved: neurology visit tue dec 22. it shows on the visit page."]


def test_other_phrasings(db):
    c = Chat(db)
    c.say("we see dr patel on the 12th")
    assert _visit(c)[0] == "2027-01-12"
    out = c.say("neurology visit jan 5 at 2pm")
    assert _visit(c)[0] == "2027-01-05"
    assert out == ["saved: neurology visit tue jan 5 at 2 pm. it shows on the visit page."]
    c.say("appt moved to jan 9")
    assert _visit(c)[0] == "2027-01-09"
    assert c.entries() == []


def test_question_for_the_neuro_unchanged(db):
    c = Chat(db)
    c.say("ask the neuro if we should do another eeg")
    assert _visit(c)[0] is None
    assert [e["kind"] for e in c.entries()] == ["doctor_question"]


def test_past_visit_does_not_set_date(db):
    c = Chat(db)
    c.say("we saw the neurologist yesterday")
    c.say("appointment went well")
    assert _visit(c)[0] is None


def test_no_date_does_not_guess(db):
    c = Chat(db)
    c.say("we have an appointment soon")
    assert _visit(c)[0] is None


def test_seizure_text_unchanged(db):
    c = Chat(db)
    c.say("he had a seizure at lunch, about 30 seconds")
    sz = c.entries("seizure")
    assert len(sz) == 1 and sz[0]["date_start"] == "2026-12-17"
    assert _visit(c)[0] is None


def test_seizure_with_appointment_still_saves_seizure(db):
    c = Chat(db)
    c.say("he had a seizure at lunch, neuro appt is jan 5")
    sz = c.entries("seizure")
    assert len(sz) == 1 and sz[0]["date_start"] == "2026-12-17" and sz[0]["count_min"] == 1


def test_a_seizure_in_the_same_text_never_takes_the_appointment_day(db):
    c = Chat(db)
    c.say("his appt is jan 5 at 2pm and he had 3 seizures")
    assert _visit(c)[0] == "2027-01-05"
    sz = [e for e in c.entries() if e["kind"] == "seizure"]
    assert len(sz) == 1 and sz[0]["precision"] == "undated" and sz[0]["date_start"] is None
    assert c.open_q() is not None  # she is asked the day; nothing lands on last January


def test_past_tense_negation_wrong_year_and_bare_time_do_not_set_it(db):
    c = Chat(db)
    for text in ("his appointment was dec 1", "appointment is not jan 5 anymore", "his appointment is jan 5 2028", "appt is at 3pm"):
        c.say(text)
        assert _visit(c) == (None, None), text
    c.say("his appointment was moved to jan 5")
    assert _visit(c)[0] == "2027-01-05"
