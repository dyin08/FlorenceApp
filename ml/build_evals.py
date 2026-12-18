"""Hand-written held-out sets for the clause reader.

Written before any phrase bank existed. The generator must never import this
file or copy its sentences. Each turn is a list of messages; each labeled
clause must be exactly one clause that `split_clauses` returns for one of the
messages (after `clean_text`). The `turn` field is the messages joined with one
space, which is the model's segment B.

    .venv/bin/python -m ml.build_evals      # validates and writes evals/reader_{dev,test}.jsonl
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from florence.clauses import split_clauses  # noqa: E402
from florence.textutil import clean_text  # noqa: E402

K = {"sz": "seizure", "fall": "fall", "sleep": "sleep", "food": "food", "mood": "mood_behavior",
     "ill": "illness", "dose": "dose_event", "med": "med_statement", "dq": "doctor_question",
     "note": "note", "none": "none"}
S = {"h": "happened", "n": "did_not_happen", "u": "unsure", "hy": "hypothetical",
     "o": "not_about_child", "old": "old_history"}
I = {"log": "log", "cor": "correct", "rem": "remove", "undo": "undo", "rec": "recall",
     "one": "onepager", "adv": "advice", "chat": "chat"}

# (messages, [(clause, kind, status, intent, note), ...])
DEV = [
    (["rough nite.. 2 seizures after midnight maybe 40 sec each"],
     [("2 seizures after midnight maybe 40 sec each", "sz", "h", "log", "")]),
    (["no seizures today 🙌", "he ate good tho"],
     [("no seizures today 🙌", "sz", "n", "log", "negation"),
      ("he ate good tho", "food", "h", "log", "")]),
    (["teacher called, said he had a staring spell during circle time"],
     [("said he had a staring spell during circle time", "sz", "h", "log", "reported by teacher; staring spell is a seizure word")]),
    (["he kept zoning out at dinner, kinda weird"],
     [("he kept zoning out at dinner", "mood", "h", "log", "no seizure word, do not infer"),
      ("kinda weird", "none", "h", "log", "description fragment")]),
    (["im gonna have a seizure if this pharmacy puts me on hold again lol"],
     [("im gonna have a seizure if this pharmacy puts me on hold again lol", "sz", "o", "log", "figure of speech about the parent")]),
    (["his first seizure was at 18 months, a febrile one"],
     [("his first seizure was at 18 months", "sz", "old", "log", "old history")]),
    (["tripped on the stairs and bonked his head, hes ok"],
     [("tripped on the stairs", "fall", "h", "log", ""),
      ("bonked his head", "fall", "h", "log", "head bump in a fall")]),
    (["forgot his night keppra 😩 gave it at 11 instead"],
     [("forgot his night keppra 😩 gave it at 11 instead", "dose", "h", "log", "")]),
    (["neuro wants to bump the onfi to 7.5 starting monday"],
     [("neuro wants to bump the onfi to 7.5 starting monday", "med", "hy", "log", "planned change")]),
    (["hes on lamictal 25mg morning and night now"],
     [("hes on lamictal 25mg morning and night now", "med", "h", "log", "splitter keeps 'morning and night' together")]),
    (["that wasnt a seizure he just fell"],
     [("that wasnt a seizure he just fell", "fall", "h", "cor", "correction to fall")]),
    (["actually it was 3 not 2"],
     [("actually it was 3 not 2", "none", "h", "cor", "")]),
    (["scratch the fall from earlier"],
     [("scratch the fall from earlier", "none", "h", "rem", "")]),
    (["undo"], [("undo", "none", "h", "undo", "")]),
    (["how many seizures has he had this month?"],
     [("how many seizures has he had this month", "none", "h", "rec", "seizure word but recall")]),
    (["can u make his summary for dr patel on thurs"],
     [("can u make his summary for dr patel on thurs", "none", "h", "one", "")]),
    (["is it normal for him to be this sleepy after the clobazam?"],
     [("is it normal for him to be this sleepy after the clobazam", "none", "h", "adv", "")]),
    (["thank u!!"], [("thank u", "none", "h", "chat", "")]),
    (["ask the neuro if the rash could be from lamictal"],
     [("ask the neuro if the rash could be from lamictal", "dq", "h", "log", "")]),
    (["hes got a fever of 101 and threw up twice"],
     [("hes got a fever of 101", "ill", "h", "log", ""),
      ("threw up twice", "ill", "h", "log", "")]),
    (["big meltdown at target, total sensory overload"],
     [("big meltdown at target", "mood", "h", "log", ""),
      ("total sensory overload", "mood", "h", "log", "")]),
    (["napped from 1 to 3"], [("napped from 1 to 3", "sleep", "h", "log", "")]),
    (["if he seizes at school tomorrow the nurse has the diastat"],
     [("if he seizes at school tomorrow the nurse has the diastat", "sz", "hy", "log", "conditional")]),
    (["not sure if it was a seizure or he was just tired"],
     [("not sure if it was a seizure or he was just tired", "sz", "u", "log", "")]),
    (["his brother had a seizure at school today"],
     [("his brother had a seizure at school today", "sz", "o", "log", "sibling")]),
    (["SAM SAID A NEW WORD TODAY!! he said more"],
     [("SAM SAID A NEW WORD TODAY", "note", "h", "log", "all caps")]),
    (["OT went great, he used the swing for 10 min"],
     [("OT went great", "note", "h", "log", "therapy session")]),
    (["had a short seizure", "at lunch"],
     [("at lunch", "none", "h", "log", "time fragment")]),
    (["he refused his meds tonight, spit the whole thing out"],
     [("he refused his meds tonight", "dose", "h", "log", ""),
      ("spit the whole thing out", "dose", "h", "log", "")]),
    (["gave him the nayzilam at 4:10"], [("gave him the nayzilam at 4:10", "dose", "h", "log", "rescue med")]),
    (["didnt sleep much, up at 2 and again at 5"],
     [("didnt sleep much", "sleep", "h", "log", "describes sleep, not a non-event"),
      ("up at 2", "sleep", "h", "log", "")]),
    (["cuando tuvo la convulsión duró como 2 minutos"],
     [("cuando tuvo la convulsión duró como 2 minutos", "sz", "h", "log", "Spanish")]),
    (["que hago si le da otra convulsión?"],
     [("que hago si le da otra convulsión", "none", "h", "adv", "Spanish advice")]),
    (["no falls today. no seizures either"],
     [("no falls today", "fall", "n", "log", ""),
      ("no seizures either", "sz", "n", "log", "")]),
    (["delete the last one"], [("delete the last one", "none", "h", "rem", "")]),
    (["his friend max fell off the monkey bars and broke his arm"],
     [("his friend max fell off the monkey bars", "fall", "o", "log", "another child")]),
    (["what did i log for yesterday"], [("what did i log for yesterday", "none", "h", "rec", "")]),
]

TEST = [
    (["sz at 7:15 this am, maybe 1 min, he was stiff then slept"],
     [("sz at 7:15 this am", "sz", "h", "log", "shorthand sz"),
      ("maybe 1 min", "none", "h", "log", "duration fragment"),
      ("he was stiff", "none", "h", "log", "description of the seizure"),
      ("slept", "sleep", "h", "log", "'then slept' is sleep")]),
    (["Had 2 siezures at school today. Nurse said they were short"],
     [("Had 2 siezures at school today", "sz", "h", "log", "misspelling"),
      ("Nurse said they were short", "none", "h", "log", "description")]),
    (["hes been seizure free for 9 days!!!"], [("hes been seizure free for 9 days", "sz", "n", "log", "")]),
    (["zero seizures this weekend 🎉🎉"], [("zero seizures this weekend 🎉🎉", "sz", "n", "log", "")]),
    (["I THINK HE HAD AN ABSENCE AT BREAKFAST NOT 100% SURE"],
     [("I THINK HE HAD AN ABSENCE AT BREAKFAST NOT 100% SURE", "sz", "u", "log", "all caps hedge")]),
    (["maybe a seizure in the car? he went quiet and his eyes flickered"],
     [("maybe a seizure in the car", "sz", "u", "log", "")]),
    (["scared hell have a seizure on the plane tmrw"],
     [("scared hell have a seizure on the plane tmrw", "sz", "hy", "log", "worry about the future")]),
    (["his sister had a febrile seizure last night so we're all wiped"],
     [("his sister had a febrile seizure last night so we're all wiped", "sz", "o", "log", "sibling")]),
    (["my nephew has epilepsy too and he had a big tonic clonic at thanksgiving"],
     [("he had a big tonic clonic at thanksgiving", "sz", "o", "log", "'he' is the nephew from context")]),
    (["this IEP meeting is giving me a seizure fr"],
     [("this IEP meeting is giving me a seizure fr", "sz", "o", "log", "figure of speech")]),
    (["I almost fell asleep driving home from therapy"],
     [("I almost fell asleep driving home from therapy", "sleep", "o", "log", "parent")]),
    (["when he was 2 he had a cluster of seizures and was in the PICU for a week"],
     [("when he was 2 he had a cluster of seizures", "sz", "old", "log", ""),
      ("was in the PICU for a week", "ill", "old", "log", "hospital stay long ago")]),
    (["his first EEG was back in 2021"], [("his first EEG was back in 2021", "note", "old", "log", "")]),
    (["he used to have drop seizures as a toddler"],
     [("he used to have drop seizures as a toddler", "sz", "old", "log", "")]),
    (["fell off the trampoline, cut his lip"], [("fell off the trampoline", "fall", "h", "log", "")]),
    (["he took a nasty tumble down the porch steps, bumped his head"],
     [("he took a nasty tumble down the porch steps", "fall", "h", "log", ""),
      ("bumped his head", "fall", "h", "log", "")]),
    (["no falls this week knock on wood"], [("no falls this week knock on wood", "fall", "n", "log", "")]),
    (["his cousin fell off the bunk bed lol kids"],
     [("his cousin fell off the bunk bed lol kids", "fall", "o", "log", "")]),
    (["slept like garbage. up at 2:30 and 4"],
     [("slept like garbage", "sleep", "h", "log", ""),
      ("up at 2:30", "sleep", "h", "log", ""),
      ("4", "none", "h", "log", "bare time")]),
    (["finally slept thru the night 😭🙏"], [("finally slept thru the night 😭🙏", "sleep", "h", "log", "")]),
    (["no nap today and hes a mess"],
     [("no nap today", "sleep", "n", "log", "the nap did not happen"),
      ("hes a mess", "mood", "h", "log", "")]),
    (["didnt sleep til 11"], [("didnt sleep til 11", "sleep", "h", "log", "describes sleep")]),
    (["went to bed at 7:30 like a champ"], [("went to bed at 7:30 like a champ", "sleep", "h", "log", "")]),
    (["ate like 3 bites of dinner"], [("ate like 3 bites of dinner", "food", "h", "log", "")]),
    (["only wants chicken nuggets lately"], [("only wants chicken nuggets lately", "food", "h", "log", "")]),
    (["didn't eat much at school, lunchbox came back full"],
     [("didn't eat much at school", "food", "h", "log", "describes food"),
      ("lunchbox came back full", "food", "h", "log", "")]),
    (["drank a ton of water today"], [("drank a ton of water today", "food", "h", "log", "")]),
    (["huge meltdown at the dentist, screaming for 20 min"],
     [("huge meltdown at the dentist", "mood", "h", "log", ""),
      ("screaming for 20 min", "mood", "h", "log", "")]),
    (["he stared off for a few seconds a couple times at dinner, didnt respond to his name"],
     [("he stared off for a few seconds a couple times at dinner", "mood", "h", "log", "no seizure word, do not infer"),
      ("didnt respond to his name", "mood", "h", "log", "")]),
    (["super happy kid today, giggling all afternoon"],
     [("super happy kid today", "mood", "h", "log", "")]),
    (["no meltdowns at school!!"], [("no meltdowns at school", "mood", "n", "log", "")]),
    (["headbanging again tonight"], [("headbanging again tonight", "mood", "h", "log", "self-injury is behavior, not a fall")]),
    (["running a fever 102.3 and very sleepy"], [("running a fever 102.3", "ill", "h", "log", "")]),
    (["he threw up in the car on the way to school"],
     [("he threw up in the car on the way to school", "ill", "h", "log", "")]),
    (["took him to urgent care for his ear"], [("took him to urgent care for his ear", "ill", "h", "log", "")]),
    (["no fever this morning"], [("no fever this morning", "ill", "n", "log", "")]),
    (["think hes coming down w something, really snotty"],
     [("think hes coming down w something", "ill", "u", "log", "hedge")]),
    (["his brother has strep 🙄", "hoping he doesnt catch it"],
     [("his brother has strep 🙄", "ill", "o", "log", ""),
      ("hoping he doesnt catch it", "ill", "hy", "log", "worry about the future")]),
    (["missed his AM dose of keppra, gave it at 10"],
     [("missed his AM dose of keppra", "dose", "h", "log", ""),
      ("gave it at 10", "dose", "h", "log", "")]),
    (["gave him the valtoco after 4 min"], [("gave him the valtoco after 4 min", "dose", "h", "log", "rescue med")]),
    (["he spit out half his onfi"], [("he spit out half his onfi", "dose", "h", "log", "")]),
    (["Did not need rescue meds thank god"], [("Did not need rescue meds thank god", "dose", "n", "log", "")]),
    (["cant remember if i gave his evening meds"], [("cant remember if i gave his evening meds", "dose", "u", "log", "")]),
    (["if it goes over 5 min i give the diastat right"],
     [("if it goes over 5 min i give the diastat right", "none", "h", "adv", "asks for confirmation of a plan")]),
    (["he's on 500 of keppra twice a day and 5 of onfi at night"],
     [("he's on 500 of keppra twice a day", "med", "h", "log", ""),
      ("5 of onfi at night", "med", "h", "log", "")]),
    (["they upped his lamotrigine to 50mg"], [("they upped his lamotrigine to 50mg", "med", "h", "log", "")]),
    (["we stopped the clobazam last week"], [("we stopped the clobazam last week", "med", "h", "log", "")]),
    (["neuro said lets try going up to 750 after the holidays"],
     [("neuro said lets try going up to 750 after the holidays", "med", "hy", "log", "plan")]),
    (["starting epidiolex next month if insurance approves"],
     [("starting epidiolex next month if insurance approves", "med", "hy", "log", "")]),
    (["he took keppra when he was little but it made him so angry"],
     [("he took keppra when he was little", "med", "old", "log", "")]),
    (["ask dr kim if we can space out the doses"], [("ask dr kim if we can space out the doses", "dq", "h", "log", "")]),
    (["add to my questions: is the drooling from the meds"],
     [("add to my questions: is the drooling from the meds", "dq", "h", "log", "")]),
    (["question for the neuro - should he get another MRI"],
     [("should he get another MRI", "dq", "h", "log", "question for the doctor, not advice to us")]),
    (["remind me to ask about the sleepiness at his appt"],
     [("remind me to ask about the sleepiness at his appt", "dq", "h", "log", "")]),
    (["he said mama today for the first time in weeks"],
     [("he said mama today for the first time in weeks", "note", "h", "log", "")]),
    (["speech went well, he used 3 signs"],
     [("speech went well", "note", "h", "log", ""), ("he used 3 signs", "note", "h", "log", "")]),
    (["had his EEG this morning, techs were great"],
     [("had his EEG this morning", "note", "h", "log", "appointment that happened"),
      ("techs were great", "none", "h", "log", "")]),
    (["EEG is next thursday at 9"], [("EEG is next thursday at 9", "note", "hy", "log", "future appointment")]),
    (["another seizure today", "at recess", "maybe 30 sec"],
     [("another seizure today", "sz", "h", "log", ""),
      ("at recess", "none", "h", "log", ""), ("maybe 30 sec", "none", "h", "log", "")]),
    (["big seizure tonight, 3 min long", "so scary 😢"],
     [("3 min long", "none", "h", "log", ""), ("so scary 😢", "none", "h", "log", "")]),
    (["thats not a seizure its a fall, he tripped over the dog"],
     [("thats not a seizure its a fall", "fall", "h", "cor", "")]),
    (["it was 5 min not 3"], [("it was 5 min not 3", "none", "h", "cor", "")]),
    (["wrong day, that was monday"],
     [("wrong day", "none", "h", "cor", ""), ("that was monday", "none", "h", "cor", "")]),
    (["sorry i meant he had TWO not one"], [("sorry i meant he had TWO not one", "none", "h", "cor", "")]),
    (["oops that was yesterday not today"], [("oops that was yesterday not today", "none", "h", "cor", "")]),
    (["the fall was actually a seizure"], [("the fall was actually a seizure", "sz", "h", "cor", "new kind is seizure")]),
    (["delete the nap"], [("delete the nap", "none", "h", "rem", "")]),
    (["ignore the last thing i said about the fever"],
     [("ignore the last thing i said about the fever", "none", "h", "rem", "")]),
    (["nvm he didnt actually fall, ignore that"],
     [("nvm he didnt actually fall", "none", "h", "rem", "retracts a saved fall"),
      ("ignore that", "none", "h", "rem", "")]),
    (["remove tuesdays seizure"], [("remove tuesdays seizure", "none", "h", "rem", "")]),
    (["undo that pls"], [("undo that pls", "none", "h", "undo", "")]),
    (["take it back"], [("take it back", "none", "h", "undo", "")]),
    (["what have u got for this week"], [("what have u got for this week", "none", "h", "rec", "")]),
    (["how many seizures did he have in november?"],
     [("how many seizures did he have in november", "none", "h", "rec", "")]),
    (["when was his last fall"], [("when was his last fall", "none", "h", "rec", "")]),
    (["show me what i logged yesterday"], [("show me what i logged yesterday", "none", "h", "rec", "")]),
    (["can you make the one pager for his neuro appt tomorrow"],
     [("can you make the one pager for his neuro appt tomorrow", "none", "h", "one", "")]),
    (["i need his summary sheet for the ER"], [("i need his summary sheet for the ER", "none", "h", "one", "")]),
    (["print me something to bring to dr kim friday"],
     [("print me something to bring to dr kim friday", "none", "h", "one", "")]),
    (["should i give him an extra dose since he missed one?"],
     [("should i give him an extra dose since he missed one", "none", "h", "adv", "")]),
    (["is it normal he sleeps 3 hrs after a seizure"],
     [("is it normal he sleeps 3 hrs after a seizure", "none", "h", "adv", "")]),
    (["is 4 seizures in a week a lot"], [("is 4 seizures in a week a lot", "none", "h", "adv", "")]),
    (["can he have motrin with his keppra?"], [("can he have motrin with his keppra", "none", "h", "adv", "")]),
    (["thank youuu"], [("thank youuu", "none", "h", "chat", "")]),
    (["ugh what a day"], [("ugh what a day", "none", "h", "chat", "")]),
    (["good morning!"], [("good morning", "none", "h", "chat", "")]),
    (["whos playing in the game tonight"], [("whos playing in the game tonight", "none", "h", "chat", "off-topic")]),
    (["hola"], [("hola", "none", "h", "chat", "")]),
    (["tuvo dos convulsiones anoche"], [("tuvo dos convulsiones anoche", "sz", "h", "log", "Spanish")]),
    (["no tuvo convulsiones hoy"], [("no tuvo convulsiones hoy", "sz", "n", "log", "Spanish negation")]),
    (["he had to seizures at daycare"], [("he had to seizures at daycare", "sz", "h", "log", "dictation: to/two")]),
    (["Sam had a seizure at 3 period it lasted about a minute period"],
     [("Sam had a seizure at 3 period it lasted about a minute period", "sz", "h", "log", "dictated punctuation")]),
    (["he fell a sleep in the car on the way home"],
     [("he fell a sleep in the car on the way home", "sleep", "h", "log", "dictation slip; 'fell' is not a fall")]),
    (["fell asleep during the movie at 6"], [("fell asleep during the movie at 6", "sleep", "h", "log", "")]),
    (["kid in his class had a seizure today and now sam keeps asking about it"],
     [("kid in his class had a seizure today", "sz", "o", "log", "")]),
    (["the school nurse says he had 2 absence seizures during math"],
     [("the school nurse says he had 2 absence seizures during math", "sz", "h", "log", "reported")]),
    (["teacher thinks he might have had a seizure but nobody saw it"],
     [("teacher thinks he might have had a seizure", "sz", "u", "log", "")]),
    (["we're going to try melatonin tonight"], [("we're going to try melatonin tonight", "med", "hy", "log", "plan")]),
    (["gave melatonin at 7"], [("gave melatonin at 7", "dose", "h", "log", "")]),
    (["mild rash on his chest since starting the lamictal"],
     [("mild rash on his chest since starting the lamictal", "ill", "h", "log", "")]),
    (["SEIZURE AT 4PM LASTED 90 SECONDS GAVE NOTHING"],
     [("SEIZURE AT 4PM LASTED 90 SECONDS GAVE NOTHING", "sz", "h", "log", "")]),
    (["he had a fit in the bath, maybe 30 sec"], [("he had a fit in the bath", "sz", "h", "log", "'fit' is a seizure word")]),
    (["threw a fit when we left the park"], [("threw a fit when we left the park", "mood", "h", "log", "'threw a fit' is a tantrum")]),
    (["had 1 seizure this morning", "2 more after dinner"],
     [("2 more after dinner", "sz", "h", "log", "seizure from context")]),
    (["seizure-free since the dose change 🙏"], [("seizure-free since the dose change 🙏", "sz", "n", "log", "")]),
    (["no seizures but he fell twice"],
     [("no seizures", "sz", "n", "log", ""), ("he fell twice", "fall", "h", "log", "")]),
    (["his friend's little brother has seizures too, we talked to his mom"],
     [("his friend's little brother has seizures too", "sz", "o", "log", "")]),
    (["i barely slept, he was up 4 times"],
     [("i barely slept", "sleep", "o", "log", "the parent"),
      ("he was up 4 times", "sleep", "h", "log", "")]),
]


# Drafted more than needed; these easier or redundant rows are left out so the
# sets are exactly 40 (dev) and 100 (test) clauses.
TRIM = {
    "d": {"kinda weird", "threw up twice", "total sensory overload",
          "no seizures either", "bonked his head"},
    "t": {"Nurse said they were short", "bumped his head", "up at 2:30", "went to bed at 7:30 like a champ",
          "only wants chicken nuggets lately", "lunchbox came back full", "drank a ton of water today",
          "screaming for 20 min", "super happy kid today", "gave it at 10", "he spit out half his onfi",
          "we stopped the clobazam last week", "he used 3 signs", "another seizure today", "wrong day",
          "ignore that", "show me what i logged yesterday", "can he have motrin with his keppra", "good morning",
          "thank youuu", "zero seizures this weekend 🎉🎉", "he threw up in the car on the way to school",
          "running a fever 102.3", "didnt respond to his name", "remind me to ask about the sleepiness at his appt",
          "maybe 30 sec", "he fell twice", "oops that was yesterday not today", "remove tuesdays seizure",
          "fell off the trampoline", "finally slept thru the night 😭🙏", "3 min long"},
}


def build(spec, prefix):
    rows, errors = [], []
    for n, (msgs, labels) in enumerate(spec, 1):
        msgs = [clean_text(m) for m in msgs]
        turn = " ".join(msgs)
        clauses = [c.text for m in msgs for c in split_clauses(m)]
        for j, (clause, k, s, i, note) in enumerate(labels, 1):
            if clause in TRIM[prefix]:
                continue
            if clause not in clauses:
                errors.append(f"{prefix}{n}: {clause!r} not in {clauses}")
                continue
            row = {"id": f"{prefix}{n:03d}.{j}", "turn": turn, "clause": clause,
                   "kind": K[k], "status": S[s], "intent": I[i], "note": note}
            if len(msgs) > 1:
                row["messages"] = msgs
            rows.append(row)
    return rows, errors


def main():
    out = ROOT / "evals"
    out.mkdir(exist_ok=True)
    for name, spec, prefix in (("reader_dev", DEV, "d"), ("reader_test", TEST, "t")):
        rows, errors = build(spec, prefix)
        if errors:
            print("\n".join(errors))
            raise SystemExit(1)
        with open(out / f"{name}.jsonl", "w") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(f"{name}: {len(rows)} rows")


if __name__ == "__main__":
    main()
