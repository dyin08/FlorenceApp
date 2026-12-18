# Florence: Sam's log and his visit page

Dana texts how Sam's day went, in her own words, at 11 pm. Florence files each text, shows her what it saved, and lets one tap fix it. Before the neurology visit, it builds a one-page summary that a doctor can read in a minute. Every line opens the words it came from.

It is a phone-first web app with no outside calls. A small model I trained reads the texts on the server, with no key and no network.

## Run it in 3 commands

Tested on macOS with Python 3.12. The pinned packages need 3.12 or newer. No `python3.12`? Run `brew install python@3.12`, or `uv venv --python 3.12`.

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m florence
```

Open http://localhost:8000 and tap **Start with six weeks of Sam's texts**. Each start makes a private log behind its own link. Open the same link in a second browser or phone to pick up the same log.

To use a real phone on the same Wi-Fi, run `FLORENCE_HOST=0.0.0.0 python -m florence` and open `http://<laptop-ip>:8000`. Offline mode needs HTTPS or localhost, so test it on the laptop or through a tunnel.

Checks:

```bash
python -m pytest -q                                    # 471 tests, rules-only and model
python evals/run_eval.py                               # 52 tuned end-to-end cases
python evals/run_eval.py --file evals/holdout5.jsonl   # the latest blind set, now 19 of 40 after its fixes. First-run scores are in the table below
python evals/run_eval.py --file evals/holdout5.jsonl --rules   # the same, without the model: 15 of 40
python -m ml.eval_reader --sets dev test               # reader heads on 140 hand-written clauses
```

The first run of each blind set, the final run of every set and the final test output are saved in `evals/runs/`.

The model files ship in `florence/model/` (22 MB). To retrain: `pip install -r requirements-train.txt`, then `python -m ml.build_evals`, `python -m ml.generate`, `python -m ml.train --epochs 4` and `python -m ml.export --final`. Export publishes all three files at once, so a running app never reads half a model.

## What it promises

- **Offline.** Nothing leaves the laptop: no API, no key, no network at run time. On the phone, a text sent with no signal waits in the outbox and files on reconnect. The last Log and Visit pages stay readable offline. Reading a new text needs the server, which runs on the laptop.
- **The model is required, and visible.** The header pill says "model" or "rules only". If the model fails to load, the server prints why, the app keeps working on the cue lists, and `tests/test_contracts.py` fails.
- **Every saved fact cites her words.** Notes about someone else, old history and hypotheticals are kept with a reason, never counted, and left off the Visit page. The page quotes only the clause behind each line.
- **One writer.** One process, one worker thread and one SQLite file. A second server on the same file refuses to start. The model reads with no database lock held.
- **Dates.** An event with a clock time keeps its calendar date: a seizure at 2:30 am is that day, at night. The 4 am boundary only decides what "today", "tonight" and "last night" mean.

## What to try in the demo

| Try | What happens |
|---|---|
| `rough morning, 2 short seizures before school, slept badly, ate fine.` | 4 entries, each with a Fix button. Sleep is dated last night. |
| `actually it was 3`, then `undo`, then `undo` | Count revised, then restored, then the save taken back. History is kept. |
| `he had a seizure the other day` | Saved without a date, plus one question with day buttons |
| `no seizures today` after a saved seizure | Florence asks which is right. A zero never silently wins. |
| `my friend's son had a seizure` | Kept as a note marked not counted. It never enters a total. |
| `hes having a seizure right now its been 6 min` | The 911 reply goes out first. Filing still runs. |
| `clobazam 10mg` | Asks: changed today, changed earlier, or was always 10mg |
| `gave keppra 500mg at 8` | Reads back "dose: keppra 500 mg, 8 am". It reads 8 pm when she sends it after 8 pm. |
| `neuro appt is jan 5` | Reads back "saved: neurology visit tue jan 5." The Visit page header shows the date. No entry is saved. |
| Tap an entry on the Log tab | The Fix sheet opens. A seizure's length ("2 min") and clock time can be set by hand, and each change is kept in its history. |
| Stop the server and send a text | It waits on the phone as "waiting to send" and files on reconnect. |
| Visit tab | Four weeks of seizure days. A day with no texts stays blank. Then the last seizure, the longest length she gave, and a before and after of the dose change, with her sleep, mood and eating texts on each side. "Described as" counts her own words for a seizure, like "staring". "After a seizure" quotes what she said came after. In the demo log it shows at 13 wk. A seizure row adds "Also that day" with her other texts from that day. Tap any line to see the clause behind it. |
| **Seizures** or **Meds** on the Log tab | Only those entries. "No seizures" days stay in the Seizures view. |
| Tap a dashed day on the Visit tab | Chat opens with the day typed in, like "sun nov 22: ". Dana writes what happened and sends it. |
| **13 wk** on the Visit tab | The same page over 13 weeks. Weeks before her first text are left off, never drawn as zeros. |
| **Print** or **CSV** on the Visit tab | Print fits one letter page, plus a continuation page for seizure rows past 6. CSV downloads every entry with her words. |

---

## Write-up

The one-page write-up, with the user flow, the architecture, how I built it, the results and the failure modes, is in [WRITEUP.md](WRITEUP.md).
The plan, the progress notes and the review plans from the build are in [docs/process](docs/process/).

## Results in full

Each blind set was scored once, before I read it. "Fully right" means every entry and every field matches. Before set 5, I changed the matcher to prefer a counted entry over a note. Sets 1 to 4 were scored before that change.

| Blind set (40 cases) | Fully right, model + cues | Fully right, rules only | Precision, model | Recall, model | Counted seizures on should-not-act cases, model / rules |
|---|---|---|---|---|---|
| 1 | 18 | 18 | 74% (42/57) | 89% (42/47) | 1 / 3 |
| 2 | 11 | 10 | 55% (48/87) | 83% (48/58) | 0 / 1 |
| 3 | 14 | 11 | 67% (48/72) | 77% (48/62) | 0 / 1 |
| 4 | 15 | 14 | 85% (55/65) | 86% (55/64) | 0 / 0 |
| 5 | 16 | 12 | 75% (57/76) | 86% (57/66) | 1 / 1 |

| Other check | Result |
|---|---|
| Unit and API tests | 471 pass, with the model and with rules only |
| Red team, 108 attack texts | 11 bug classes found. All 11 fixed, each with a test |
| Promise test, 448 texts in both modes | No crash, every quote is her text, every undated entry has a question, every counted seizure has a seizure word. It found 2 crashes on the way, both fixed |
| Replay of 6 weeks | 9 seizures before the dose change and 4 after, info on 11 and 13 of 14 days, 1 correction, 1 removal, 1 range |
| 52 tuned cases | 52 fully right in both modes |
| Blind sets 1 to 5 after their fixes (no longer blind) | 37, 36, 37, 38 and 19 of 40. No should-not-act case counts a seizure |
| Reader heads, 100 test clauses | Model 94% kind, 97% status, 97% intent. Cues alone 80%, 86%, 91% |
| int8 model vs full precision | Same label on 100% of dev and test clauses; 6 ms for 5 clauses on CPU |

## All known failure modes

| Case | Today | Next |
|---|---|---|
| Phrasing neither reader knows | Note with her words, one-tap refile | Real opted-in texts for training |
| Model and cues wrong the same way | Dated readback, Fix, undo | A second model as tie-break |
| A fragment texted much later ("at lunch") | Merged within 10 min, else a note | Reply-to threading |
| Same event told twice | The same words within 10 min: kept as possible, and Florence asks "same one or another?" The same event told in different words is not detected | Match on time and length too |
| "today" after midnight | 4 am day boundary, dated readback | Learn her boundary |
| Missing days read as zero | Every count prints beside its days with info | An evening check-in |
| Wrong phone clock offline | Over 7 days old or in the future: Florence asks the day | Per-device clock skew |
| Emergency phrased past the patterns | Patterns over-fire on purpose. A seizure happening now is always saved, even when the model reads "won't stop" as a what-if. A stress pass of 95 panic texts found 43 with no 911 reply. The patterns now catch typos ("still sezing"), "its been 6 minutes", "hes blue", "3 seizures in a row" and "should i call 911". A bare length ("10 minutes", "about 5"), "HELP" alone and a start and end clock time ("started at 7:02 its 7:08") still get no 911 reply | Model flag as a second signal |
| A look-alike that counts | A stress pass saw a counted seizure with no question on 10 of 82 look-alike texts with the model and 24 of 82 with rules only. "seized up his bike chain", "went to a seizure support group", "his last seizure was in september", "googled seizure types" and "had a nightmare that he seized" are now notes. "was that a seizure?" is now saved as possible, not counted. "last month was rough, like 12 seizures" still counts with the model. Fix and undo correct it | More look-alike cues and training lines |
| An open-ended count | "at least 4 seizures" is saved as exactly 4, and "5+ seizures" loses its number | A lower-bound count field |
| Two days in one clause | "he had 2 seizures yesterday and 1 today" saves only the 2. "2 seizures yesterday and 1 seizure today" saves both | Read a bare count before a day word as its own seizure |
| A date written another way | "15 dec" and "12-15" are read as today, and "dec 15 2025" drops the year. "dec 15" and "12/15" work | Day-first and year patterns |
| `undo` after a visit date | "undo" does not put the old visit date back. Sending the right date replaces it | Keep the old date in the history |
| Drug name not on the list | Kept as she wrote it | A reviewed drug list |
| Forwarded share link | Unguessable token, generic title, `noindex`, no referrer | Expiry and revocation |
| Pronouns across texts ("he had another one") | Linked within a turn and to her texts from the last 30 min | Reply-to threading |
| Other children by name | Household names (Nora in the demo) are kept as notes. Any other first name before "had a seizure" is kept with its count and length, not counted, and Florence asks "was this Sam?" A name later in the sentence ("he said emma had one") is missed | A setup screen for household names |
| Unseen phrasing | 11 to 18 of 40 blind cases fully right. In set 5, matched counts were right 28 of 31 times; the misses were extra entries and parts of day | Real opted-in texts for training |
| Another language | "dos convulsiones" saves 1 seizure, not 2 | Refuse counts outside English |
| Appointments | "his appointment is jan 5" and "neuro appt is next tuesday" set the visit date. Past tense, "not jan 5" and a bare time do not. Other wording, like "dr patel wants to see him jan 5", is still saved as a note. It can land on a past date or join the entry before it. A seizure in the same text is saved with no day, and Florence asks which day. "undo" does not bring back the old visit date | A wider appointment reader, with undo |
| An aura before a seizure | Once a seizure is saved for that day, "aura before the seizure" is kept as possible and Florence asks "is this about that one, or another one?" As the first text of the day it still counts one seizure | An aura label in the reader |
| After-effects | Once a seizure is saved for that day, "he was so sleepy for an hour after the seizure" gets the same question, and "that one" keeps it as a note. Without the word "seizure" it is filed under Sleep. The Visit page quotes it under "After a seizure" only on a day with a sure seizure, and only for wording like "after the seizure", "afterwards" or a clause ending in "after". "then slept 2 hours" is missed | Link after-effects to the seizure before them |
| Seizure descriptions | "Described as" matches a short list of plain words, like "staring" and "shaking". It skips her questions, denials, the doctor's words and other people. Type names like "focal" and "absence" are never counted, and a word off the list is left as not described | A reviewed word list |
| "Also that day" on a seizure row | It shows her other texts from the same day. It does not say one caused the other, and the night before is not included | Include the night before |
| A day or time she says she doesn't know | "lately", "over the weekend" and "Saturday or Sunday" stay undated, with a day question. "told me tonight" is when she heard, not when it happened. Set 5 caught 4 such fields before the fix | More blind sets |

**On iMessage:** every option already has a number, replies are plain ASCII (67 of 379 test replies run past 160 characters and would need splitting), texts are idempotent on a client id, and a 2.5 s quiet window joins a burst into one turn. Moving to SMS is a transport change, not a redesign.

All data in this repo is made up.
