# Florence: from an 11pm text to a visit page a doctor can trust

I built one interface and one workflow. The interface is a phone-first web app with Chat, Log and Visit tabs. The workflow is Dana's daily log, which becomes the one-pager she brings to Sam's neurology visit. I also took three of the optional hard parts: corrections with history, counts set against a dose change, and no signal.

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

A fine-tuned MiniLM labels each clause with a kind, a status and an intent. It is a 22 MB int8 ONNX file that runs on the laptop CPU. The model writes no text, so it cannot add a word. Code finds every count, length, time, drug and dose. A seizure counts only when the model and the cue lists both say it happened, with a seizure word in her text. Any disagreement becomes one question or a note. Every fact has append-only revisions, a changeset per turn for undo, and a pointer to the clause it came from.

## How I built it: 5 blind sets, each scored once

I wrote a plan, and six review agents attacked it. I built the deterministic core first: time, quantities, safety gates and storage. Meanwhile a separate agent trained the reader on 13,000 generated turns. The app always runs on the cue lists alone, so the model never blocked the demo. I replayed six simulated weeks of Dana through the real pipeline, then fixed what 52 messy cases exposed. Because I had tuned against those 52, I ran a loop five times. A fresh agent that never saw the code wrote 40 cases. I scored them once, saved the output, and fixed the bug classes they exposed, not the individual cases. The next set measured that round. At the end I installed the would-be commit into an isolated venv. That caught a tokenizers release that silently dropped the model, so the requirements are now pinned.

## Results: with the model, 2 of 45 should-not-act blind cases got a counted seizure

| Blind set | Fully right, model | Fully right, rules only | Precision, model | Recall, model | Counted on should-not-act, model |
|---|---|---|---|---|---|
| 1 | 18 of 40 | 18 | 74% | 89% | 1 of 10 |
| 2 | 11 of 40 | 10 | 55% | 83% | 0 of 13 |
| 3 | 14 of 40 | 11 | 67% | 77% | 0 of 7 |
| 4 | 15 of 40 | 14 | 85% | 86% | 0 of 6 |
| 5 | 16 of 40 | 12 | 75% | 86% | 1 of 9 |

The set 5 miss was voice typing: "Sam had a seizure" for "saw a kid have a seizure", then "not Sam." Set 5 also caught 4 fields I filled in that she said she didn't know, such as a day for "over the weekend". I fixed both classes. All 289 tests pass. On 100 hand-written test clauses, the model gets all three labels right 91% of the time, against 68% for the cue lists alone.

## Failure modes

| Case | Today | Next |
|---|---|---|
| Unseen phrasing | 11 to 18 of 40 blind cases are fully right. The misses are mostly extra or missing entries and wrong parts of the day | Real opted-in texts for training |
| Other children by name | Household names stay notes. Any other first name is not counted until she answers "was this Sam?" | A setup screen for names |
| Model and cues wrong the same way | Dated readback, Fix, undo | A second model as tie-break |
| Same event told twice | Same words within 10 minutes: Florence asks "same one or another?" Different words are not caught | Match on time and length |
| Missing days read as zero | Each count prints beside the days it has info for | An evening check-in |
| Wrong phone clock offline | Over 7 days old or in the future: Florence asks the day | Per-device clock skew |
| Emergency phrased past the patterns | Patterns over-fire on purpose | The model as a second signal |

What I skipped: reminders, a real phone number, photos, sign-in, more than one child, and the model on the phone. The same ONNX file can run in the browser through WebAssembly.
