# Florence progress

As of Fri Dec 18, 2026, 4:15 pm. I started at 1:06 pm, so about 3 hours 10 minutes of the 6-hour budget are spent.

## The build works end to end

- Dana texts in the Chat tab. Florence files each text, reads it back with a Fix button, and asks at most one question at a time.
- The Log tab lists every entry with the words it came from. The Visit tab builds the one-pager, and every line opens its source clause.
- Everything runs on the laptop with no outside calls. A trained MiniLM reader (22 MB, int8 ONNX) labels clauses. Code owns every number, date and dose.
- 213 tests pass with the model and with rules only, also in an isolated venv holding only the 72 files of the would-be commit. The output is saved in `evals/runs/`.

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

## The last fix pass: 4 invented fields and 1 counted miss gone

- **Set 5's counted miss.** Voice typing wrote "Sam had a seizure" for "saw a kid have a seizure". She then texted "not Sam." A bare "not Sam" now removes the seizure named just before it, and "saw a kid" marks someone else.
- **Fields she said she didn't know.** "lately" and "over the weekend" stay undated with a day question. "told me tonight" is when she heard, not when it happened.
- **"Then one at home" after a count** is one more seizure, not one of the earlier ones.
- **Household names.** Each family has a household list, Nora in the demo. "nora threw up" is a note, never Sam's.
- **From sets 2 to 4:** dictated punctuation, per-drug dose entries, "after" states joined to the seizure, ER details joined to the seizure, typo forms such as "b4 school" and "kepra".

## The first review (florence-plan-review.md)

- **Taken:** most of its 16 issues, including the agreement rule for seizures, one open question at a time, scoped zeros, corrections with history, and quoting her words on every line.
- **Not taken:** deferring the trained model and deferring offline, because you chose both.
- **Cut:** possible-repeat detection. It is listed as a failure mode.

## The second review: 11 of 12 points are done

| Point | Status |
|---|---|
| 1. Define the offline promise | Done, in the README |
| 2. Missing model must not hide | Done: header pill, a stderr line, a failing contract test |
| 3. Corrections inside one burst | Done, with a test; both texts are cited |
| 4. Freeze the model contract | Done: label order test |
| 5. Model artifact milestones | Done: atomic publish, 100% int8 vs fp32 agreement, CPU load test |
| 6. No DB lock during inference | Done, with a test and restart tests |
| 7. Isolated environment | Done. It caught tokenizers 1.0 silently dropping the model; requirements are pinned |
| 8. Text cleaning and the 4,000 cap | Done: over-long text is refused, never cut |
| 9. Visibility policy | Done: notes about others, history and hypotheticals stay off the Visit page |
| 10. Eval independence, saved output | Done: 5 blind sets scored once, pytest output saved |
| 11. Single worker | Done: a file lock refuses a second worker |
| 12. Verify from a clean checkout | Partly. Verified from a copy of the would-be commit. A real clone needs the pushed repo |

## What is left

1. You push to the private GitHub repo and invite @michelleweon and @RyanZWhalen. I ran `git init` but made no commit.
2. After the push, clone it fresh and run the README's commands once.
3. `.env` is unused and gitignored. It can be deleted with your OK.
