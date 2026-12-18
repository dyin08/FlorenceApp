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


LOOK_ALIKES = [
    "seized up his bike chain", "my back seized up carrying him", "the police seized my neighbors car lol",
    "went to a seizure support group", "his last seizure was in september", "its been 3 weeks since his last seizure",
    "googled seizure types for an hour", "had a nightmare that he seized in the pool", "dreamt he had a seizure",
    "incase he has a seizure at grandmas i packed diastat",
]


def _counted(chat):
    return [e for e in chat.entries() if e["kind"] == "seizure" and (e.get("count_min") or 0) >= 1
            and not e.get("note_reason") and e.get("certainty") == "sure"]


@pytest.mark.parametrize("text", LOOK_ALIKES)
def test_look_alike_is_not_a_counted_seizure(chat, text):
    chat.say(text)
    assert not _counted(chat)


@pytest.mark.parametrize("text", ["he seized at lunch", "sam seized in the car", "he seized up and fell, about a minute",
                                  "he had a seizure today, worse than last week"])
def test_a_real_seizure_still_counts(chat, text):
    chat.say(text)
    assert _counted(chat)


def test_history_words_never_silence_an_emergency():
    assert [g for g in gates.check("hes seizing right now, worse than last month") if g.kind == "emergency"]


@pytest.mark.parametrize("text", ["was that a seizure?", "was that a seizure??", "is this a seizure?",
                                  "was that a seizure or a tic", "how long is too long for a seizure"])
def test_asking_whether_it_was_a_seizure_is_never_a_counted_seizure(chat, text):
    chat.say(text)
    assert not _counted(chat)


def test_a_seizure_followed_by_a_question_still_counts(chat):
    chat.say("he had a seizure at 3, should i call the dr?")
    assert _counted(chat)
