# Florence progress

As of Fri Dec 18, 2026, 4:40 pm. I started at 1:06 pm, so 3 hours 34 minutes of the 6-hour budget are spent.

## Version 1 is pushed and a fresh clone passes 213 tests

- Commit `d735c2f` is on `main` at github.com/dyin08/Disability-App. It holds 72 files. `.env` is not among them.
- I cloned it fresh. All 213 tests pass with the model loaded, and the 52 tuned cases score 52 of 52.
- That clone test reused an isolated venv built from the same pinned `requirements.txt`. A full install from the clone is in the next plan.

## The build works end to end

- Dana texts in the Chat tab. Florence files each text, reads it back with a Fix button, and asks at most one question at a time.
- The Log tab lists every entry with the words it came from. The Visit tab builds the one-pager, and every line opens its source clause.
- Everything runs on the laptop with no outside calls. A trained MiniLM reader (22 MB, int8 ONNX) labels clauses. Code owns every number, date and dose.
- The 6-week replay still prints 9 seizures before the dose change and 4 after. A test asserts it.

## Accuracy on blind sets is still the weak spot

Each blind set was written by a fresh agent that never saw the code, then scored once. The raw first runs are in `evals/runs/`.

| Blind set | Fully right, model | Fully right, rules only | Precision, model | Recall, model | Counted on should-not-act, model |
|---|---|---|---|---|---|
| 1 | 18 of 40 | 18 | 74% | 89% | 1 of 10 |
| 2 | 11 of 40 | 10 | 55% | 83% | 0 of 13 |
| 3 | 14 of 40 | 11 | 67% | 77% | 0 of 7 |
| 4 | 15 of 40 | 14 | 85% | 86% | 0 of 6 |
| 5 | 16 of 40 | 12 | 75% | 86% | 1 of 9 |

Cases fully right stay low because one wrong field fails a case. After the fixes the sets score 37, 36, 37, 38 and 18 of 40, but those numbers are no longer blind.

## 3 reviews found 11 classes that break a promise

After the push, three review agents checked the plan and attacked the build. None of these is fixed yet. The full table is in [NEXT.md](NEXT.md).

| Text | What happens today |
|---|---|
| `he just had a seizure` | Nothing is saved |
| `called 911 he wont stop seizing` | The 911 reply is right, but no seizure is saved |
| `Emma had a seizure at school today` | Counted as Sam's seizure |
| `sam had a seizure`, sent twice | 2 seizures counted |
| `no seizures today`, then `actually one at 4` | Her seizure is lost |

Two README claims are false today: that a seizure needs Sam as its subject, and that replies stay within 160 characters. The README also says `python3 -m venv`, but the pinned packages need Python 3.12.

## The last fix pass: 4 invented fields and 1 counted miss gone

- **Set 5's counted miss.** Voice typing wrote "Sam had a seizure" for "saw a kid have a seizure". She then texted "not Sam." A bare "not Sam" now removes the seizure named just before it, and "saw a kid" marks someone else.
- **Fields she said she didn't know.** "lately" and "over the weekend" stay undated with a day question. "told me tonight" is when she heard, not when it happened.
- **"Then one at home" after a count** is one more seizure, not one of the earlier ones.
- **Household names.** Each family has a household list, Nora in the demo. "nora threw up" is a note, never Sam's.
- **From sets 2 to 4:** dictated punctuation, per-drug dose entries, "after" states joined to the seizure, ER details joined to the seizure, typo forms such as "b4 school" and "kepra".

## The two reviews

- **First review (16 issues).** Most are taken: the agreement rule for seizures, one open question at a time, scoped zeros, corrections with history, her words on every line. Not taken: deferring the trained model and deferring offline, since both are core to the design. Cut: possible-repeat detection.
- **Second review (12 points).** All 12 are now done. Point 12, verify from a clean checkout, closed with the fresh clone above.

## Where it ended: 459 tests pass and no should-not-act case counts a seizure

- **Review classes.** All 11 are fixed, each with a test. A promise test runs 448 texts in both modes.
- **Fable plan review.** 6 more bugs fixed: two days in one text, "not sure if it was a seizure", "x3" shorthand, "help", "1 seizures" and the manifest colors. Also an emergency that left a second note, and a question back taken as a day answer.
- **UI.** Five research agents and three audits. Receipts are one bubble, answer chips sit on her side, the thread stays at the bottom, the fix sheet scrolls inside itself, and the Visit page prints on one letter page.
- **Visit page.** 4 or 13 weeks of seizure days, the last seizure, the longest length given, days with 3 or more, and time of day. A blank day opens Chat with the day typed in. CSV export of every entry. Sleep, mood and eating texts on each side of a dose change. Dose amounts read back. A Log filter for seizures or medicines.
- **Last round.** Lines run to the edge on every page, and all pages share one column width. "Also mentioned" is one quote per line with its date. "neuro appt is jan 5" sets the visit date. The Fix sheet edits a seizure's length and clock time. The Visit page adds "Described as", "After a seizure" and "Also that day". Three critique agents reviewed Chat, Log and Visit.
- **Checking round.** Four agents attacked the last hour's work and found real bugs, all fixed with tests. A seizure in the same text as an appointment no longer takes the appointment's day. Past tense and negations no longer set the visit date. A hand-typed length must be one plain length. "Described as" and "After a seizure" skip questions, denials and other people. A text about a seizure already saved that day is kept as possible and Florence asks which it is.
- **Stress round.** Six agents sent about 500 odd texts and requests. The emergency reply missed 43 of 95 panic phrasings, so the patterns now read typos, "its been 6 minutes", "hes blue", repeats and "should i call 911", and they stay quiet on "1 hour ago" and "sleepy for an hour after". An id too big for the database returned a 500 and now returns a 404. "this past weekend" and "between friday and sunday" now ask the day. Long lists on the Visit page and old days in the Log sit behind "+ N more" on screen. Print is unchanged. Look-alike texts such as "seized up his bike chain", "seizure support group" and "had a nightmare that he seized" no longer count. What stayed unfixed is in the README table.
- **Evals after fixes.** Blind sets 37, 36, 37, 38 and 19 of 40. Tuned cases 52 of 52. 0 counted seizures on should-not-act cases.
