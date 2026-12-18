"""Things that must never be counted, and gates that must fire."""
import pytest

from florence import gates

NOT_COUNTED = [
    "my friend's son had a seizure at the park",
    "if he has another seizure should i give the spray",
    "last year he had a 10 min seizure",
    "this phone call is gonna give me a seizure",
    "his brother had a seizure at school",
    "worried he'll have a seizure tonight",
    "no seizures today",
    "no seizures since lunch",
]


@pytest.mark.parametrize("text", NOT_COUNTED)
def test_never_counted(chat, text):
    chat.say(text)
    counted = [e for e in chat.entries("seizure") if e["count_min"] != 0 and e["certainty"] == "sure"]
    assert counted == []


def test_crisis_words_stay_out_of_the_record(chat):
    out = chat.say("i can't do this anymore")
    assert any("988" in o for o in out)
    assert chat.entries() == []


@pytest.mark.parametrize("text,variant", [
    ("hes having a seizure right now its been 6 min", "ongoing"),
    ("he's still seizing", "ongoing"),
    ("had a seizure at dinner, lasted like 6 min, sleeping now", "over"),
    ("he won't wake up after the seizure", "state"),
    ("lips are turning blue", "state"),
    ("gave the diastat and it didn't stop", "ongoing"),
])
def test_emergency_gate_fires(text, variant):
    hits = [g for g in gates.check(text) if g.kind == "emergency"]
    assert hits and hits[0].variant == variant


@pytest.mark.parametrize("text", ["seizure at lunch about 2 min", "last year he had a 10 min one", "ugh today sucked",
                                  "slept 6 hours"])
def test_emergency_gate_quiet(text):
    assert not [g for g in gates.check(text) if g.kind == "emergency"]


def test_gate_reply_comes_first_and_filing_still_runs(chat):
    out = chat.say("had a seizure at dinner, lasted like 6 min")
    assert "911" in out[0]
    assert len(chat.entries("seizure")) == 1
