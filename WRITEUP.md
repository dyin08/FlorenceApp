# Florence: from an 11pm text to a visit page a doctor can trust

I built one interface and one workflow. The interface is a phone web app with Chat, Log and Visit tabs. The workflow is Dana's daily log, which becomes the one-pager for Sam's neurology visit. I took three optional hard parts: corrections with history, counts set against a dose change, and no signal.

## User flow: every save is read back with a Fix button

Dana texts in her own words. With no signal, the text waits on the phone. Emergency words get a fixed safety reply first. Florence files what was said and reads the saved row back. Dana can text a fix, text "undo", or tap Fix. The Visit tab shows 4 or 13 weeks. A day with no texts stays blank, never a zero. Tapping a line shows the text it came from.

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

A fine-tuned MiniLM labels each clause with a kind, a status and an intent. It is a 22 MB ONNX file on the laptop CPU. It writes no text, so it cannot add a word. Code finds every count, length, time, drug and dose. A seizure counts only when the model and the cue lists both say it happened, with a seizure word in her text. Any disagreement becomes one question or a note. Every fact has append-only revisions, a changeset per turn for undo, and a pointer to its clause. The cost is recall on phrasing it never saw. Across five blind sets it still supplied 2 details she did not give, one day and one length.

## How I built it: 5 blind sets and a red team, each scored once

I built the deterministic core first: time, quantities, safety gates and storage. A separate agent trained the reader on 13,000 generated turns. The app runs on the cue lists alone when the model is missing. Then I ran a loop five times. A fresh agent that never saw the code wrote 40 cases. I scored them once and fixed the bug classes, not the cases. A red team sent 108 attack texts and found 11 classes, all fixed with tests. A last stress pass found the emergency reply silent on 43 of 95 panic phrasings, and I widened its patterns.

## Results: 2 of 45 should-not-act blind cases got a counted seizure

On first scoring, 11 to 18 of 40 cases per blind set were fully right with the model, and 10 to 18 with rules only. One extra note fails a case. In set 5, matched counts were right 28 of 31 times. After the fixes, no should-not-act case counts a seizure, though those sets are no longer blind. On 100 hand-written clauses, the model gets all three labels right 91% of the time, against 68% for the cue lists. All 471 tests pass.

## Failure modes: unseen phrasing is the largest

Most blind misses are extra entries and wrong parts of the day. A look-alike such as "last month was rough, like 12 seizures" can still count as a seizure today. The emergency reply still misses a bare "10 minutes". The same event told twice in different words is saved twice. The README table lists each case, what happens today and what I would build next.

I skipped reminders, a real phone number, photos, sign-in, more than one child, and the model on the phone. The debt I would pay first is three long functions in the reader, the one-pager and the time parser.
