"""One case per bug class the first blind set found. Phrased apart from that set on purpose."""
import pytest

CASES = [
    # filler after an event is part of it, not a note
    (["seizure at breakfast, about 30 sec. he's fine now"], [("seizure", 0, "morning", 1)]),
    # a day named once carries to a clause that names only a part of the day
    (["yesterday he had a seizure at lunch and then wouldn't take his bedtime meds"],
     [("seizure", -1, "midday", 1), ("dose_event", -1, "night", None)]),
    # a new day word ends the carry
    (["Last night he couldn't settle till 11. This morning he had a seizure, and then he bit his brother"],
     [("sleep", -1, "night", None), ("seizure", 0, "morning", 1), ("mood_behavior", 0, None, None)]),
    # "one at X and one at Y" are separate seizures when they account for all of them
    (["had 2 seizures today, one before school and one after dinner"],
     [("seizure", 0, "morning", 1), ("seizure", 0, "evening", 1)]),
    # a single seizure described twice is one entry
    (["only one seizure today, a long one at bedtime"], [("seizure", 0, "night", 1)]),
    # a device with "seizures" is a figure of speech
    (["the car is having seizures again lol"], []),
    # a clause after one about someone else is about them too
    (["his older brother had a seizure at practice, we're in the ER with him"], []),
    # old history carries across its sentence
    (["for background, he had his first seizure at 2 and was in the hospital for a week"], []),
    # an elliptical zero after a seizure is a scoped zero
    (["seizure at 7am, maybe 20 sec. nothing since then"], [("seizure", 0, "morning", 1), ("seizure", 0, None, 0)]),
    # a correction that names the new kind changes the kind
    (["he had a seizure at dinner", "scratch that, not a seizure, he tripped and fell"], [("fall", 0, "evening", 1)]),
    # someone else acting on the child is about the child
    (["my mom gave him his morning meds twice by accident"], [("dose_event", 0, None, None)]),
    # the injury in the next clause belongs to the fall
    (["he fell off his bike yesterday and got a nosebleed"], [("fall", -1, None, 1)]),
    # "didn't count" is about the count, not an event
    (["a few seizures this afternoon, honestly didn't count"], [("seizure", 0, "afternoon", None)]),
    # classes the third and fourth blind sets found, phrased apart from them
    # dictated punctuation splits sentences
    (["he had a seizure at 4 this afternoon period it lasted about 30 seconds period he is fine now"],
     [("seizure", 0, "afternoon", 1)]),
    # "it was not a seizure" inside a fall report is about the fall
    (["he slipped on the wet floor at lunch and hit his knee, it was not a seizure, he just slipped"], [("fall", 0, "midday", 1)]),
    # "another one" after a single seizure is a second seizure
    (["seizure at 7 this morning, about a minute. then he had another one at lunch"],
     [("seizure", 0, "morning", 1), ("seizure", 0, "midday", 1)]),
    # a doctor list named by its doctor
    (["put on the neuro list: can he do swim team with his seizures"], [("doctor_question", 0, None, None)]),
    # a state after the seizure belongs to it
    (["seizure in the car around 5, about 40 sec. he was so groggy after"], [("seizure", 0, "evening", 1)]),
    # a rescue dose almost given was not given
    (["long seizure at bedtime, about 3 min, we almost gave the valtoco but it stopped"], [("seizure", 0, "night", 1)]),
    # a clock time beats "tonight" for the part of the day
    (["seizure at 6 tonight while he was in the bath"], [("seizure", 0, "evening", 1)]),
    # words about the texting are not a note
    (["catching up on today. seizure at lunch, maybe 20 sec"], [("seizure", 0, "midday", 1)]),
    # falls without a number keep no number
    (["he kept tripping all day, lost count"], [("fall", 0, None, None)]),
    # a second clause about the same med change is the same entry
    (["neuro upped his clobazam to 10mg, first bigger dose is tonight"], [("med", 0, None, None)]),
    # classes from the last fix pass, phrased apart from the blind sets
    # a sibling named in the family setup is not Sam
    (["nora threw up twice tonight, poor thing"], []),
    # "that was nora not sam" takes the entry off his log
    (["he fell down the stairs this morning", "wait no that was nora not sam"], []),
    # classes the fifth blind set found, phrased apart from it
    # when she was told is not when it happened
    (["his grandma called me this morning, he had a seizure at her house yesterday"], [("seizure", -1, None, 1)]),
    # "then one at home" after a count is one more, not one of them
    (["the nurse said 2 or 3 drop seizures at school today. Then one at home after dinner, about 5 sec"],
     [("seizure", 0, None, 2), ("seizure", 0, "evening", 1)]),
    # voice typing heard "Sam" for "saw"; a bare "not Sam." takes off the seizure named before it
    (["Sam had a seizure at the park around 2",
      "argh voice text. I said SAW a kid have a seizure at the park. not Sam. Sam's fine"], []),
    # "b4" is before
    (["2 short seizures b4 school"], [("seizure", 0, "morning", 2)]),
    # one dose entry per drug
    (["keppra and clobazam given at 8 tonight"], [("dose_event", 0, None, None), ("dose_event", 0, None, None)]),
    # "he did have" is emphasis, not a negation
    (["no seizures today, but he did have a meltdown at pickup"],
     [("seizure", 0, None, 0), ("mood_behavior", 0, "afternoon", None)]),
    # "it was about 2 minutes" after a seizure is its length, not a correction
    (["seizure at 6 tonight. it was about 2 minutes. he barely ate dinner"],
     [("seizure", 0, "evening", 1), ("food", 0, "evening", None)]),
]


def _day(e, chat):
    from datetime import date
    return None if e["date_start"] is None else (date.fromisoformat(e["date_start"]) - chat.now.date()).days


@pytest.mark.parametrize("texts,want", CASES)
def test_bug_class(chat, texts, want):
    for t in texts:
        chat.say(t, minutes=0)
    got = sorted(((e["kind"], _day(e, chat), e.get("part") if e["kind"] not in {"dose_event", "med"} else None,
                   e["count_min"] if e["kind"] in {"seizure", "fall"} else None)
                  for e in chat.entries() if not e.get("note_reason")), key=repr)
    norm = sorted(((k, d, p if k not in {"dose_event", "med"} else None, c) for k, d, p, c in want), key=repr)
    assert got == norm
    counted = [e for e in chat.entries("seizure") if e["count_min"] and e["certainty"] == "sure"]
    assert sum(e["count_min"] for e in counted) == sum(c for k, _, _, c in want if k == "seizure" and c)


def test_counted_and_compound_lengths():
    from florence.quantities import find_durations
    assert [d.seconds for d in find_durations("I counted to about 45")] == [45]
    assert [d.seconds for d in find_durations("it lasted 1 min 20 sec")] == [80]
    assert [(d.seconds, d.bound) for d in find_durations("shorter than 10 sec")] == [(10, "max")]
