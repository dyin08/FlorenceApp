# Florence: from an 11pm text to a visit page a doctor can trust

I built one interface and one workflow. The interface is a phone web app with Chat, Log and Visit tabs. The workflow is Dana's daily log, which becomes the one-pager she brings to Sam's neurology visit. I also took three of the optional hard parts: corrections with history, counts set against a dose change, and no signal. The Visit page opens with 4 or 13 weeks of seizure days. A day with no texts stays blank and never becomes a zero. Tapping it opens Chat with that day typed in. Before and after a dose change, the page sets seizure counts beside her sleep, mood and eating texts. It also counts her own words for a seizure, like "staring", and quotes what she said came after one.

## User flow: every save is read back with a Fix button

```mermaid
flowchart TD
  A[Dana texts in her own words] --> B{Signal}
  B -- no --> C[Kept on the phone, waiting to send] --> D
  B -- yes --> D{Emergency or crisis words}
  D -- yes --> E[Fixed safety reply first] --> F
  D -- no --> F[Florence files what was said]
  F --> G{Model and cue lists agree}
  G -- no --> H[1 question or a note, never a count] --> I
  G -- yes --> I[Readback of the saved row, Fix button]
  I --> J{Right}
  J -- no --> K[Text a fix, undo, or tap Fix] --> I
  J -- yes --> L[Visit tab one-pager]
  L --> M[Tap a line: the clause it came from]
```

## Architecture: 1 process, 0 network calls

```mermaid
flowchart LR
  APP[Phone app + outbox + service worker] -->|client id| API[FastAPI, 1 process]
  API --> MSG[(messages)] --> TW[Turn worker, 2.5 s quiet window]
  TW --> CL[Clause splitter]
  CL --> RD[ONNX reader, 3 heads] --> AG[Agreement rule]
  CL --> CU[Cue lists, quantities, time] --> AG
  AG --> REC[(entries, revisions, changesets, questions)]
  REC --> OP[One-pager] --> API
```

A fine-tuned MiniLM labels each clause with a kind, a status and an intent. It is a 22 MB int8 ONNX file that runs on the laptop CPU. The model writes no text, so it cannot add a word. Code finds every count, length, time, drug and dose. A seizure counts only when the model and the cue lists both say it happened, with a seizure word in her text. Any disagreement becomes one question or a note. Every fact has append-only revisions, a changeset per turn for undo, and a pointer to the clause it came from. The cost is recall. A reader that cannot write text misses phrasing it never saw. In return it never adds a word.

## How I built it: 5 blind sets and a red team, each scored once

I wrote a plan, and review agents attacked it. I built the deterministic core first: time, quantities, safety gates and storage. Meanwhile a separate agent trained the reader on 13,000 generated turns. The app runs on the cue lists alone when the model is missing, so the model never blocked the demo. I replayed six weeks of Dana through the real pipeline and fixed what 52 messy cases exposed.

Then I ran a loop five times. A fresh agent that never saw the code wrote 40 cases. I scored them once, saved the output, and fixed the bug classes they exposed, not the cases. A red team then sent 108 attack texts and found 11 classes. I fixed all 11, each with a test. Last, a promise test runs 448 texts in both modes. It checks that nothing crashes, every quote is her text, every undated entry has a question, and every counted seizure has a seizure word. It found two crashes, and I fixed both.

## Results: 2 of 45 should-not-act blind cases got a counted seizure

| Blind set | Counted on should-not-act, model | Fully right, model | Fully right, rules only |
|---|---|---|---|
| 1 | 1 of 10 | 18 of 40 | 18 |
| 2 | 0 of 13 | 11 of 40 | 10 |
| 3 | 0 of 7 | 14 of 40 | 11 |
| 4 | 0 of 6 | 15 of 40 | 14 |
| 5 | 1 of 9 | 16 of 40 | 12 |

In set 5, matched counts were right 28 of 31 times. "Fully right" needs every entry and field to match, so one extra note fails a case. The set 5 miss was voice typing: "Sam had a seizure" for "saw a kid have a seizure", then "not Sam." I fixed that class. After the fixes, no should-not-act case in any set counts a seizure, though those sets are no longer blind. On 100 hand-written clauses, the model gets all three labels right 91% of the time, against 68% for the cue lists alone. All 376 tests pass.

## Failure modes: unseen phrasing is the largest

| Case | Today | Next |
|---|---|---|
| Unseen phrasing | 11 to 18 of 40 blind cases fully right. Most misses are extra entries and parts of the day | Real opted-in texts for training |
| Other children by name | Household names stay notes. Any other first name is not counted until she answers "was this Sam?" | A setup screen for names |
| Model and cues wrong the same way | Dated readback, Fix, undo | A second model as tie-break |
| Same event told twice | Same words within 10 minutes: Florence asks "same one or another?" Different words are not caught | Match on time and length |
| Missing days read as zero | Each count prints beside the days it has info for | An evening check-in |
| Another language | "dos convulsiones" saves 1 seizure, not 2 | Refuse counts outside English |
| Appointments | "appt is jan 5" sets the visit date. Other wording is still filed as a note, sometimes on a past date | A wider appointment reader |

What I skipped: reminders, a real phone number, photos, sign-in, more than one child, and the model on the phone. The same ONNX file can run in the browser through WebAssembly. The debt I would pay first is three long functions: `reader._read_turn` (333 lines), `onepager.build` (265) and `timeparse.resolve` (262).
