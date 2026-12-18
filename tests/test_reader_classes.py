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
    # "just" is not a correction: the model alone never turns a new event into a fix
    (["he just had a seizure"], [("seizure", 0, None, 1)]),
    (["sam just fell off the couch"], [("fall", 0, None, 1)]),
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


@pytest.mark.parametrize("text", ["called 911 he wont stop seizing", "HES SEIZING RIGHT NOW WHAT DO I DO",
                                  "seizure started 5 min ago still going gave diastat",
                                  "he had a seizure and now he wont wake up"])
def test_emergency_saves_the_seizure(chat, text):
    replies = chat.say(text, minutes=0)
    assert "911" in replies[0]
    counted = [e for e in chat.entries("seizure") if e["count_min"] == 1 and e["certainty"] == "sure"]
    assert len(counted) == 1
    assert not any("medical advice" in r or "add it to your questions" in r for r in replies)
    assert not any("what-if" in r for r in replies)


@pytest.mark.parametrize("text", ["every time he goes quiet i'm convinced he's seizing",
                                  "what do I do if he has a seizure longer than 5 min in the car? call 911 first?",
                                  "our wifi keeps having seizures tonight"])
def test_emergency_words_without_an_event_save_no_seizure(chat, text):
    chat.say(text, minutes=0)
    assert not [e for e in chat.entries("seizure") if e["count_min"]]


@pytest.mark.parametrize("text", ["Emma had a seizure at school today", "emma had 2 seizures today, about a minute each",
                                  "She had a seizure at school", "at school today emma had a seizure"])
def test_unknown_name_is_kept_not_counted_and_asked(chat, text):
    replies = chat.say(text, minutes=0)
    assert not [e for e in chat.entries("seizure") if not e.get("note_reason")]
    assert any("was this sam?" in r for r in replies)


@pytest.mark.parametrize("answer,counted", [("yes", 2), ("no", 0)])
def test_was_this_sam_answer_keeps_count_and_length(chat, answer, counted):
    chat.say("emma had 2 seizures today, about a minute each", minutes=0)
    chat.say(answer)
    es = [e for e in chat.entries("seizure") if not e.get("note_reason")]
    assert sum(e["count_min"] for e in es) == counted
    if counted:
        assert es[0]["duration_s"] == 60


@pytest.mark.parametrize("text", ["Bubba had 2 seizures this morning", "he had a seizure at lunch",
                                  "Nurse had to give valtoco, seizure lasted 4 min"])
def test_words_for_him_still_count(chat, text):
    chat.say(text, minutes=0)
    assert [e for e in chat.entries("seizure") if e["count_min"] and not e.get("note_reason")]


@pytest.mark.parametrize("answer,left", [("1", 1), ("2", 2)])
def test_same_text_twice_asks_same_or_another(chat, answer, left):
    chat.say("sam had a seizure")
    chat.say("sam had a seizure")
    assert len([e for e in chat.entries("seizure") if e["certainty"] == "sure"]) == 1
    assert chat.open_q()["kind"] == "repeat"
    chat.say(answer)
    assert len([e for e in chat.entries("seizure") if e["certainty"] == "sure"]) == left
    assert len(chat.entries("seizure")) == left


@pytest.mark.parametrize("fix", ["actually one at 4", "actually he had one at 4"])
def test_correcting_a_zero_to_one_keeps_the_seizure(chat, fix):
    chat.say("no seizures today")
    chat.say(fix)
    es = chat.entries("seizure")
    assert [(e["count_min"], e["time_local"]) for e in es] == [(1, "16:00")]


@pytest.mark.parametrize("text,days", [("no seizures yesterday or today", ["2026-12-16", "2026-12-17"]),
                                       ("no seizures yesterday and today", ["2026-12-16", "2026-12-17"]),
                                       ("no seizures monday and tuesday", ["2026-12-14", "2026-12-15"]),
                                       ("no falls sat or sun", ["2026-12-12", "2026-12-13"])])
def test_two_day_zero_is_a_zero_for_each_day(chat, text, days):
    chat.say(text)
    es = chat.entries()
    assert sorted(e["date_start"] for e in es) == days
    assert all(e["count_min"] == 0 and e["scope"] == "day" for e in es)


@pytest.mark.parametrize("text", ["he faked a seizure to get out of school lol", "pretended to have a seizure as a joke",
                                  "our cat biscuit had another seizure this am", "our dog max had a seizure"])
def test_fake_and_pet_seizures_are_not_counted(chat, text):
    chat.say(text, minutes=0)
    assert not [e for e in chat.entries("seizure") if e["count_min"] and not e.get("note_reason")]


def test_my_7_year_old_is_asked_not_dropped(chat):
    replies = chat.say("my 7 year old had 2 seizures today", minutes=0)
    assert not [e for e in chat.entries() if e.get("note_reason") == "not_about_child"]
    if any("did sam have one?" in r for r in replies):  # the model doubted it; the cue lists alone count it
        chat.say("yes")
    assert sum(e["count_min"] for e in chat.entries("seizure") if e["certainty"] == "sure") == 2


@pytest.mark.parametrize("text,dur", [("seizure tonight around 8 he was asleep 2 hrs after", None),
                                      ("he had a 30 sec seizure and was groggy for 20 min", 30),
                                      ("seizure at 7:15 this morning, he was still asleep in bed, about 45 sec", 45)])
def test_sleep_after_is_not_the_seizure_length(chat, text, dur):
    chat.say(text, minutes=0)
    assert [e["duration_s"] for e in chat.entries("seizure")] == [dur]


@pytest.mark.parametrize("text", ["seizure 2 months ago", "he had a seizure a couple weeks ago"])
def test_weeks_or_months_ago_has_no_made_up_day(chat, text):
    chat.say(text, minutes=0)
    assert [e["date_start"] for e in chat.entries("seizure")] == [None]
    assert chat.open_q()["kind"] == "day"


def test_an_age_is_not_a_clock_time(chat):
    chat.say("he had his first seizure at 18 months", minutes=0)
    assert all(e["time_local"] is None for e in chat.entries())


def test_sleep_after_a_seizure_is_the_same_day(chat):
    chat.say("seizure at lunch, about 2 min, then he slept for an hour", minutes=0)
    assert {e["kind"]: e["date_start"] for e in chat.entries()} == {"seizure": "2026-12-17", "sleep": "2026-12-17"}


@pytest.mark.parametrize("text,counts", [("3 seizures today, 2 yesterday", {"2026-12-17": 3, "2026-12-16": 2}),
                                         ("3 seizures monday, 2 tuesday, none wednesday",
                                          {"2026-12-14": 3, "2026-12-15": 2, "2026-12-16": 0}),
                                         ("had a seizure at lunch, two today", {"2026-12-17": 1})])
def test_a_count_for_another_day_is_its_own_entry(chat, text, counts):
    chat.say(text, minutes=0)
    assert {e["date_start"]: e["count_min"] for e in chat.entries("seizure")} == counts


@pytest.mark.parametrize("text,n", [("seizure x3 today", 3), ("sz x2 this am, ~30s each", 2), ("3x seizures today", 3)])
def test_shorthand_counts(chat, text, n):
    chat.say(text, minutes=0)
    assert [e["count_min"] for e in chat.entries("seizure")] == [n]


@pytest.mark.parametrize("texts", [["he was staring off for like 10 seconds, not sure if it was a seizure"],
                                   ["sam had a seizure", "not sure if that was a seizure actually"]])
def test_not_sure_it_was_a_seizure_is_only_possible(chat, texts):
    for t in texts:
        chat.say(t)
    assert [e["certainty"] for e in chat.entries("seizure")] == ["unsure"]


@pytest.mark.parametrize("text", ["help", "what can you do?", "why did you save that"])
def test_help_explains_and_saves_nothing(chat, text):
    out = chat.say(text, minutes=0)
    assert "in your own words" in out[0] and chat.entries() == []


def test_an_emergency_leaves_no_second_note(chat):
    chat.say("help he's seizing and won't stop", minutes=0)
    assert [e["kind"] for e in chat.entries()] == ["seizure"] and chat.open_q() is None


def test_a_question_back_is_not_the_answer_to_which_day(chat):
    chat.say("2 seizures on the 31st", minutes=0)
    q = chat.open_q()
    assert q is not None and q["kind"] == "day"
    chat.say("what did i log today", minutes=1)
    assert [e["precision"] for e in chat.entries("seizure")] == ["undated"]


@pytest.mark.parametrize("text,count", [("mon dec 14: no seizures", 0), ("mon dec 14: 2 short seizures", 2),
                                        ("sat nov 21: 1 seizure at lunch", 1)])
def test_a_filled_blank_day_lands_on_that_day(chat, text, count):
    chat.say(text, minutes=0)
    es = chat.entries("seizure")
    day = "2026-11-21" if "nov 21" in text else "2026-12-14"
    assert len(es) == 1 and es[0]["count_min"] == count and es[0]["date_start"] == day


@pytest.mark.parametrize("text,said", [("gave keppra 500mg at 8", "dose: keppra 500 mg, 8 pm"),
                                       ("gave 5mg clobazam tonight", "dose: clobazam 5 mg"),
                                       ("keppra 2x daily", "keppra twice a day (not confirmed)"),
                                       ("missed his 8pm keppra", "missed dose: keppra, 8 pm")])
def test_the_readback_keeps_the_amount_she_typed(chat, text, said):
    out = chat.say(text, minutes=0)
    assert said in out[0]
