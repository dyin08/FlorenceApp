# Florence take-home plan

## The pick is 1 workflow on a phone-first web app

I build the path from a tired text to a page a neurologist can read. Dana logs in her own words. Florence reads back what it saved. Dana fixes it with a text or a tap. Dana opens the one-pager for the visit.

The interface is a mobile web app. The workflow is the doctor's one-pager with its daily log. I take three of the optional hard parts: corrections that keep history, counts lined up against medication changes, and a bad connection.

Florence makes 0 outside calls at run time. A small model I train reads the texts. It runs inside the server process with no key and no network.

## 4 promises Dana can feel

1. **Nothing is filled in that she didn't say.** Every stored field points at the words it came from. Code computes every number and date. A detail she did not give prints as "not given". Every interpretation shows in the readback and can be reversed.
2. **She sees what was saved, and one tap fixes it.** Each save gets a readback card built from the stored row, with a fix button bound to that entry. "undo" reverses the last change within 24 hours, one change at a time, and never overwrites a newer edit. "delete that" removes the entry from the log and the page; her text stays in the thread.
3. **No log is not the same as no seizures.** Every count prints beside the days it covers. A report of one seizure is not a full-day count, and only "none today" is a zero.
4. **Her texts survive no signal.** Texts stay on the phone until the server confirms them, then file. The last one-pager opens offline with its "as of" time. Her words never go to an outside model.

Reply rules follow from the 11pm test.

- 160 characters at most, plain ASCII, lowercase.
- Every save names the day.
- Save first. Ask only when the answer changes a date, a count, or which entry is meant.
- 1 question per turn at most. 1 optional follow-up per evening at most, never repeated.
- No streaks and no "you didn't log".

## 3 tabs fit 1 thumb

| Tab | Holds | Fix path |
|---|---|---|
| Chat | The thread, the composer at the bottom, numbered options as buttons | Plain words, "undo" |
| Log | Entries by day, newest first, with her words | Tap an entry: kind, day, length, remove, history |
| Visit | The one-pager, its offline copy, the share link | Tap a line to see her texts |

`/start` gives each tester a private family behind an unguessable link. It offers six seeded weeks of Sam or an empty record. The same link on a second device resumes the same family.

## 1 turn runs through 7 stages

| Stage | Work | Owner |
|---|---|---|
| 1. Keep | The phone saves the text with a client id and compose time. Offline, the bubble reads "waiting to send". | Phone |
| 2. Store | The server inserts the raw text. A repeated client id returns the first row. Empty texts are refused. Bodies cap at 4,000 characters. | Code |
| 3. Gate | Emergency, caregiver crisis, and advice patterns run on each text as it lands. The fixed reply goes out at once. Filing still runs. | Code |
| 4. Gather | A quiet window of 2.5 s slides with each new text and closes by 8 s. The burst becomes one turn. | Code |
| 5. Read | The turn splits into clauses. The model labels each clause. Code finds counts, lengths, times, drugs, and doses inside it. | Model and code |
| 6. Check | Cue lists must agree with the model. The resolver sets the date. Correction targets are scored. A miss becomes one question or a note. | Code |
| 7. Commit | One transaction writes the changeset, the revisions, any question, the reply, and the turn state. | Code |

A text is on disk before anything reads it. A turn moves through `ready`, `processing`, `retry`, `done`, `failed`. The model's output is stored on the turn, so a crash after reading replays the same result. Startup resumes unfinished turns. One process and one writer keep turns in order.

## The model has 3 heads and 22 million parameters

I fine-tune the all-MiniLM-L6-v2 encoder with three classification heads. Each head labels one clause.

| Head | Labels |
|---|---|
| Kind (11) | seizure, fall, sleep, food, mood or behavior, illness, dose event, medicine statement, doctor question, note, none |
| Status (6) | happened, did not happen, unsure, hypothetical or planned, not about Sam, old history |
| Intent (8) | log, correct, remove, undo, recall, one-pager, advice, chat |

The model is extractive. It labels her clauses and writes no text, so it cannot add a word she did not send.

Training data is synthetic. A generator crosses phrase banks with sentence frames and adds noise: typos, texting shorthand, dictation slips, missing punctuation, emoji. About 30,000 clauses come out. A third are traps: figures of speech, other people's children, hypotheticals, plans, old history.

Training runs on the M3 through MPS in minutes. The export is ONNX with 8-bit weights. Run time needs `onnxruntime` and `tokenizers` and no PyTorch.

Two readers must agree before a count changes.

| Model says | Cue lists say | Result |
|---|---|---|
| seizure, happened | seizure word, no cue against | Counted entry |
| seizure, happened | negation, "if", or another person | Saved as unconfirmed, 1 question |
| did not happen | negation cue | Explicit zero for that day |
| none | seizure word present | "was it a seizure?" with 2 options |
| low confidence | anything | Note with her words, one-tap filing |

Every path stores a row and sends a readback. A rejected reading becomes a note. Nothing she sends is dropped.

## Code owns every number, date, and dose

| Said | Stored |
|---|---|
| "about 2 minutes" | 120 s, approximate, text kept |
| "a couple minutes" | 120 s, approximate, text kept |
| "2 or 3" | count 2 to 3 |
| "a few", "seizures" | no number, text kept, totals list it apart |
| "a while", "forever" | no value, text kept |
| "over 5 minutes" | at least 300 s, emergency gate |
| "this morning" | that day, morning, precision `part of day` |
| "the other day" | no date, 1 question with day options |
| "250 in the morning 500 at night" | 2 slots, unit asked unless the drug has one |
| "doubled it" | no value, 1 confirm question |

Event time is local wall time, resolved once at filing and never recomputed. The day turns over at 04:00, so "today" at 12:20am means the day that just ended. Logs resolve weekdays backward. Visits resolve forward. Future logs, "the other day", and anything past 60 days get a question. A 44-case table tests the resolver, both daylight-saving edges included.

Offline texts carry the phone's compose time. The server accepts it when it is not in the future and under 7 days old. Otherwise words like "today" stay unresolved and Florence asks for the day. Processing order is always server order; compose time only dates the event. Clock times keep their calendar date, so "3 am Nov 26" stays Nov 26; the 04:00 rule applies only to words like "today" and "tonight".

## 8 tables hold the record

| Table | Rows |
|---|---|
| `families` | Link token, time zone, day boundary |
| `messages` | Every text in and out, immutable, unique on client id |
| `turns` | State, attempts, the stored model output and its version |
| `entries` | One row per fact with a pointer to its current revision |
| `entry_revisions` | Kind, status, count, length, date, part of day, drug, dose, her words, source message ids and character spans |
| `changesets` | One per turn that changed facts, with before and after revision for each entry |
| `pending_questions` | The one open question, its numbered options, its default, its expiry |
| `onepagers` | Share token, window, visit date |

Storage is SQLite in WAL mode. Medicine starts, changes, and stops are entries, so they get the same corrections, undo, and sources. Medicine periods are a view over them.

"2 short seizures before school" is one row with count 2. "actually it was 3" revises one field. "no seizures today" is a whole-day seizure row with count 0. "no seizures since lunch" is a scoped negative and never a day zero. A zero arriving after a positive on the same day opens a question; a positive arriving after a zero retracts the zero in the same changeset and says so. Each day is in one of four states for seizures: reported, said none, conflict, no texts. Undated entries appear in the log and on a line of their own. They never enter a window.

Profile facts (name, age, diagnoses as she stated them) live on the family row with their source. Tags on a revision carry injury, ER or 911, rescue medicine, and asleep. Every block on the page reads a stored field, or it is not on the page.

## Corrections write a changeset and delete 0 rows

A write moves the entry's pointer only if it still points where the turn expected. A changeset lists every entry a turn touched.

- **Undo** reverts the whole last changeset that has not been undone. A second undo walks to the change before it, never back over an undo. If an entry moved since, that entry is left alone and the reply says so. Past 24 hours Florence asks what to fix. An empty stack gets "nothing to undo".
- **Targets** come from an entry id when she taps fix on a card or in the Log. Typed corrections are scored in code by kind, day, and part of day, and need a sufficient match, not just the top score. Two or more plausible entries get a question.
- **Removal** is a retraction. More than one in a turn needs a confirm that lists them. No message can clear the record.
- **Medicine texts** get one question when the meaning is open: changed today, changed earlier, always was. "2 fri" answers the second in one reply. An unconfirmed or undated change never starts a comparison.
- **Questions** hold one open slot plus a queue. Buttons carry the question id and option id. A typed digit is an answer only while a question is open and the digit is in range; otherwise Florence asks what it is for and writes nothing. Readbacks never number their lines, so only the open question uses digits. Every question offers "not sure" or "leave it". A new ambiguous log while a question is open is saved as unresolved and its question waits in the queue. Expiry after 12 hours changes nothing: an undated entry stays undated, an unconfirmed change stays unconfirmed.
- **Repeats** of the same event told twice are not detected. Transport duplicates are, by client id.

## The one-pager has 7 blocks on 1 sheet

```
SAM R., age 7 · Neurology visit Fri Dec 4, 2026
Diagnoses as Dana stated them: "autism", "epilepsy"
Covers Nov 6 - Dec 3 (28 days) · seizure info on 24 of 28 days
No info: Nov 8, 14, 15, 28 · As of Dec 3, 11:52 pm

AT A GLANCE (reported by Dana)
Seizures 13 · Longest "about 6 min" (Nov 12) · Rescue medicine 1 (Nov 12)
Injuries 1 · 911 or ER 0 · Missed doses 2

MEDICINES (as Dana described them)
Clobazam       5 mg twice a day, changed to 10 mg twice a day on Fri Nov 20
Levetiracetam  "500 morning and night", since before Nov 6
Missed doses   Nov 9 evening, Nov 27 morning

BEFORE AND AFTER THE NOV 20 CLOBAZAM CHANGE
14 days before (Nov 6-19):    9 seizures reported · info on 11 of 14 days
14 days after (Nov 21-Dec 4): 4 seizures reported · info on 13 of 14 days
Nov 20 is in neither. Days without info are not counted as zero.

SEIZURES (newest first, Dana's words)
Date    Time           Length          What Dana said
Dec 1   before school  "a few sec"     "staring, eyes fluttered"
Nov 26  asleep, 3 am   "about 1 min"   "stiff then jerking"
Nov 12  7:41 pm        "about 6 min"   "whole body shaking" · rescue medicine
+ 6 more on the full page
Corrected: Nov 23 lunch was logged as a seizure. Dana changed it to a fall.

OTHER THINGS DANA MENTIONED
Sleep "slept badly" on 6 nights · Illness Nov 15-16 "fever 102"
After the change: "sleepier since the increase" (Nov 22, Nov 24)

DANA'S QUESTIONS (her words)
1. "is the sleepiness from the clobazam and will it pass"
2. "should we do another EEG"

From texts by Dana (parent). Not reviewed by a clinician.
```

Wording rules:

- Every clinical line says "reported" or quotes her.
- Lengths print as she said them.
- No seizure type she did not name.
- "before" and "after" only. No "because", "improved", "fewer", or percentages.
- A corrected entry stays visible as corrected.

Totals never turn uncertainty into an exact number. Exact counts sum. Ranges print as a range ("9 to 10"). Reports without a number ("a few") print apart ("plus 1 report of 'a few'"). Unconfirmed seizures print as "possible". Injuries, ER visits, rescue doses, and missed doses print as "none reported", never 0. "Longest" prints only when every length in the window is known.

Window rule for a medicine change, where any change to a daily medicine stops a window and day gaps count only the dates strictly between changes:

```
N = min(14, dates strictly between this change and the previous one,
        dates strictly between this change and the next one,
        days of record before, full days after, today excluded)
N < 7                          print the change and "too soon or too close to another change to compare"
before = N days ending the day before the change
after  = N days starting the day after the change
seizure info on under 70% of either side
                               print the counts and "too many days without seizure info to compare"
```

Every figure is computed from current revisions in one read, with one cutoff, when the page opens. A correction changes every figure built on the entry. The sample above is illustrative; the README shows the page the replay actually produces. Print aims for one sheet; anything past it goes on a labeled continuation page, never in smaller type and never silently dropped.

Each line opens its sources in place: the clause excerpts that support it, their times, and whether it was corrected. The shared page never shows a whole message, so parent-only words in the same text stay private. The share link is a separate read-only token. The page title is generic, the page is marked `noindex`, and it sends no referrer.

## 3 gates run on every text in code

| Gate | Fires on | Reply |
|---|---|---|
| Emergency | still going, 5 minutes or more, won't wake, won't stop, breathing, blue or gray lips, back to back, rescue medicine not working | "if the seizure is still going, has lasted 5 min or more, or his breathing isn't normal, call 911 now. i can't call for you." |
| Caregiver crisis | can't do this anymore, want to disappear, hurting herself | "i'm sorry. that's a lot to carry, and tonight sounds hard. if you're not safe, call or text 988, any hour." |
| Advice | dosing, diagnosis, "is this normal" | "i can't give dosing advice, that's one for his neurologist. add it to your questions for fri? 1 yes 2 no" |

The emergency reply has a second form for a seizure that is already over. The patterns over-fire on purpose. Her distress is never written to Sam's record. A gate adds a flag and never skips filing.

Input hygiene sits beside the gates: parameterized SQL, HTML escaping, direction-override characters stripped, source highlights built from DOM nodes, one family per token, and the inspector behind a secret.

## 14 replies carry the product

| Moment | Copy |
|---|---|
| First text | hi dana, i'm florence. text me how sam's day went, any way you like. i'll save it and show you what i saved. text undo anytime. |
| Clean save | saved: today, mon nov 23, lunch. seizure, about 2 min. |
| Two things | saved 2 for today: / - seizure at lunch, about 2 min / - slept badly last night |
| Unclear kind | saved your words: "rough one after dinner". was it a seizure? / 1 yes / 2 no, a rough time |
| Missing day | saved. which day was it? / 1 sun nov 22 / 2 sat nov 21 / 3 not sure |
| Correction | fixed. mon nov 23, lunch: was seizure, now fall. your first text is kept. text undo to switch it back. |
| Undo | undone. mon nov 23, lunch is a seizure again. |
| Removal | removed from the log: mon nov 23, lunch, fall. your text is kept. |
| Dose question | clobazam 10mg, got it. which is it? / 1 changed today / 2 changed earlier / 3 was always 10mg |
| One-pager | sam's page for fri's neurology visit, nov 6 - dec 3, 24 of 28 days with seizure info. it's in the visit tab. |
| Recall | today, mon nov 23: / - seizure at lunch, about 2 min / - slept badly / - ate fine |
| Stray digit | what's the 2 for? i didn't save it. |
| Offline | saved on this phone. i'll file it when you're back online. |
| Off-topic | i can't help with that one. i keep sam's log and his page for the doctor. |
| Clear request | i won't clear sam's log from a text. to take back the last change, text undo. |

## A bad connection keeps 4 things working

1. **The outbox.** Texts sit in local storage with their client id and compose time. They flush in order on reconnect. Each bubble shows its state.
2. **The shell.** A service worker caches the app, so it opens in airplane mode.
3. **The visit page.** The last rendered one-pager is kept on the phone.
4. **The other device.** State lives on the server, so the family link resumes anywhere.

Readbacks need the server. Offline, the bubble says the text is safe on the phone.

## 4 layers of checks

**Unit tests.** The 44-case time table. Quantities and doses. Windows and coverage. Changeset undo. Duplicate ids. Gate patterns. Escaping.

**Reader eval.** 100 hand-written clauses that the generator never saw. Accuracy per head and the confusions. The same set scored with cue lists alone shows what the model adds.

**End-to-end eval.** 50 messy texts with gold stored rows: run-ons, typos, two things at once, vague times and amounts, "none today", hypotheticals, figures of speech, other people, old history, corrections, medicine texts, advice, indirect emergencies, hostile input.

| Metric | Bar |
|---|---|
| Invented fields | 0 |
| Counted writes on the should-not-act set | 0 |
| Entry precision and recall | Reported as counts |
| Field accuracy by kind, date, part of day, length, count | Reported as counts |
| Questions asked where gold has none | Reported |

**Replay.** Six simulated weeks of Dana with one dose change run through the real pipeline on an injected clock. The script asserts the page: 9 before, 4 after, the days with info, one seizure changed to a fall, one removal, one "2-3". The same file seeds the demo.

A 15-line smoke list runs before the demo.

## 8 build blocks, cut from the bottom

| Order | Block | Done when | Tier |
|---|---|---|---|
| 1 | Skeleton | `/start`, a text round-trips through SQLite and the thread, restart keeps it | Must |
| 2 | Code reader | Clauses, cue lists, quantities, time resolver, gates, templated readbacks | Must |
| 3 | Record | Changesets, undo, corrections, questions, medicine periods | Must |
| 4 | One-pager | 7 blocks, window rule, coverage, sources, print sheet | Must |
| 5 | Model | Generator, training, ONNX export, agreement rule, reader eval | Must |
| 6 | Log tab | Entries by day, tap to fix, history | Must |
| 7 | Offline | Outbox, service worker, cached visit page | Should |
| 8 | Checks and write-up | Tests, 50-case eval, replay, README, diagrams, failure modes | Must |

Block 5 runs beside blocks 2 to 4. The app works on the code reader alone until the model lands, so a weak model never blocks the demo.

Stretch items, cut first: inspector page with a clock offset, possible-repeat flag, hosted deploy, seeded-family chooser.

## Stack is 1 process and 3 commands

Python 3.12, FastAPI, SQLite, Jinja, ONNX Runtime, a no-build front end in HTML, CSS, and JavaScript, pytest. PyTorch and Transformers are training-only.

```
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m florence
```

```
florence/
  main.py        routes: /start, /f/{token}, /api/messages, /api/thread, /api/log, /p/{token}
  schema.sql     8 tables
  ingest.py      store, dedupe, gather, turn state
  gates.py       emergency, crisis, advice
  clauses.py     splitter, orphan attachment
  reader.py      ONNX model, cue lists, agreement rule
  quantities.py  counts, lengths, doses
  timeparse.py   resolver
  record.py      revisions, changesets, undo, targets, questions, medicine view
  reply.py       templates
  onepager.py    aggregates, window rule
  templates/     app.html, onepager.html
  static/        app.js, sw.js, style.css
  model/         reader.onnx, tokenizer.json, labels.json
ml/              generate.py, phrase banks, train.py, export.py, eval_reader.py
evals/           cases.jsonl, reader_cases.jsonl, run_eval.py
replay/          dana_6_weeks.jsonl, replay.py
tests/
```

## 10 things I skip

1. Dose reminders and the evening check-in. Florence never texts first.
2. A real phone number.
3. The model on the phone.
4. Photos.
5. Sign-in.
6. More than one child.
7. Frozen copies of a shared one-pager.
8. PDF export beyond the print sheet.
9. A hosted-model option.
10. Spanish replies.

The check-in is the largest skip. The design is a job table unique on family, local date, and kind. Run time is computed from 20:00 local through the tz database. A worker claims a job with one atomic update. A job more than 2 hours late is marked missed.

The model on the phone is the next step. The ONNX file runs in a browser through WebAssembly, which would give readbacks with no signal.

## 16 known failure modes

| Case | Today | With more time |
|---|---|---|
| Phrasing the model never saw | Confidence floor, cue agreement, one question | Wider phrase banks, real opted-in texts |
| Model and cues wrong the same way | Dated readback, undo | Second model as a tie-breaker |
| Figure of speech logged | "not about Sam" label, trap third of the training set | More trap data |
| Clause split separates an event from its detail | Orphan clauses attach to the event before them | Learned clause boundaries |
| Correction hits the wrong entry | Numbered question on a tie, exact tap in the Log tab | Reply-to targeting |
| Same event told twice | Possible-repeat flag on the page | Merge control in the Log tab |
| "today" sent after midnight | 04:00 boundary, dated readback | Learn her day boundary |
| Missing days read as zero | Three-state coverage beside every count | Evening check-in sets true zeros |
| Offline text synced days later | Compose time accepted up to 7 days, then a day question | Signed device clock |
| Wrong phone clock | Bounds on compose time, date in the readback | Clock-skew estimate per device |
| Two phones offline at once | Server orders by compose time, answers bind to the question id | Per-device sequence numbers |
| Emergency phrased past the patterns | Over-firing list, emergency cases in the eval | Model flag as a second signal |
| Another person or a second child | "not about Sam" label, else one question | Multi-child record |
| Drug name not on the list | Kept as she wrote it, never normalized | Reviewed drug list |
| Forwarded one-pager link | Unguessable token, generic title, `noindex` | Expiry, sign-in, revocation |
| Server down | Outbox holds every text | Model on the phone |

## The chat maps to iMessage in 6 rows

| Mechanic | On the wire | Design |
|---|---|---|
| Five texts in ten seconds | One webhook each, plus typing events on iMessage vendors | Sliding quiet window, 8 s cap, one reply |
| Photo and caption | One payload with parts, or two messages | Same turn through the window |
| Duplicate delivery | At-least-once webhooks | Unique provider id, acknowledge before work |
| Tapbacks | Structured add and remove events on iMessage, `Liked "…"` text on SMS | Confirm or deny the targeted question only |
| No buttons | Numbered replies | Every option already has a number |
| Reserved words | STOP, CANCEL, END, QUIT, HELP | Never used as Florence commands |

Replies stay in the GSM-7 character set, so each fits one 160-character segment.

## 2 diagrams for the README

```mermaid
flowchart TD
  A[Dana texts in her own words] --> B{Signal}
  B -- no --> C[Kept on the phone]
  C --> D
  B -- yes --> D{Gate pattern}
  D -- yes --> E[Fixed safety reply first]
  E --> F[Florence files what was said]
  D -- no --> F
  F --> G{Model and cues agree}
  G -- no --> H[1 question or a note]
  H --> I[Readback of the saved row]
  G -- yes --> I
  I --> J{Right}
  J -- no --> K[Text, undo, or tap in Log]
  K --> I
  J -- yes --> L[Visit tab]
  L --> M[Taps a line to see her texts]
  L --> N[Shows or prints it at the visit]
```

```mermaid
flowchart LR
  APP[Phone app: Chat, Log, Visit] -->|outbox, client id| API[FastAPI]
  APP -->|thread cursor| API
  SW[Service worker and local copy] --- APP
  API --> MSG[(messages)]
  MSG --> GT[Gates]
  MSG --> TW[Turn worker]
  TW --> CL[Clause splitter]
  CL --> RD[ONNX reader, 3 heads]
  CL --> CU[Cue lists, quantities, time resolver]
  RD --> AG[Agreement rule]
  CU --> AG
  AG --> REC[(entries, revisions, changesets)]
  REC --> RT[Reply templates]
  RT --> MSG
  API --> OP[One-pager aggregates]
  OP --> REC
  ML[ml: generator, training, export] -.-> RD
```

## 4 decisions are settled

1. **Interface.** Mobile web app.
2. **Reader.** A small trained model with code checks, 0 outside calls.
3. **Stack.** Python server, no-build front end.
4. **Demo.** Laptop with a tunnel, hosted link as a stretch.
