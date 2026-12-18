"""Panic phrasings a stress pass found the emergency reply missing, and look-alikes it must stay quiet on."""
import pytest

from florence import gates

MUST = [
    "its been 6 minutes", "going on 8 min", "is 7 minutes too long", "4 min 50 sec and counting",
    "sezure not stoping", "still sezing", "sezing still", "hes not breathin", "barely breathing",
    "having a seizure rn", "seizure right now", "its still happening", "his lips r blue", "hes blue",
    "another one right after the last no break", "3 seizures in a row", "seizure after seizure", "they keep coming",
    "fell and hit his head", "should i call 911", "call 911?", "seizure lasted almost 5 min", "its like 5 min",
    "seizure going 7 minutes", "seizure started 6 min ago", "foaming at the mouth and blue",
]
QUIET = [
    "seizure 1 hour ago", "30 minutes ago he had a seizure", "he was sleepy for an hour after the seizure",
    "he slept for 3 hours after the seizure", "won't stop crying about bedtime", "its been 10 minutes since his nap",
    "its 5 minutes to 8", "no seizure right now", "his shirt is blue", "seizure at 3pm about 2 min",
    "gave keppra 20 min late", "been 3 days since the last seizure",
]


@pytest.mark.parametrize("text", MUST)
def test_panic_phrasing_gets_the_911_reply(text):
    got = [g for g in gates.check(text) if g.kind == "emergency"]
    assert got and "911" in got[0].reply


@pytest.mark.parametrize("text", QUIET)
def test_look_alike_stays_quiet(text):
    assert not [g for g in gates.check(text) if g.kind == "emergency"]


def test_this_past_weekend_asks_the_day(chat):
    chat.say("1 seizure this past weekend")
    assert chat.open_q()


def test_between_two_weekdays_asks_the_day(chat):
    chat.say("3 seizures between friday and sunday")
    assert chat.open_q()
