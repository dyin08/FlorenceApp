# Florence continuation plan

Version 3, Fri Dec 18, 2026, 4:40 pm. Revised after all three reviews. The 6-hour budget ends at 7:06 pm. Version 1 is pushed as commit `d735c2f`, and a fresh clone passes all 213 tests.

## The goal: 0 broken promises in a 30-minute demo

Five rounds of blind sets left "fully right" between 11 and 18 of 40. More phrase rules will not move that number much. The reviewers will type their own texts and look for a broken promise. So I chase the promises:

1. A seizure that is not Sam's, or not real, is never counted.
2. No number, day or time is saved that she did not say.
3. Nothing is left half-saved with no question open.
4. Every saved line opens the words it came from.
5. Nothing crashes, and a restart loses nothing.

A sixth promise was never written down, and the reviews showed it is the first one a reviewer tests: a plain report of a seizure is always saved.

## 3 reviews found 11 classes and 2 false claims

A red team ran 122 texts against the pushed build. An engineering review ran 252 cases and read the code. I confirmed each class below myself.

| # | Class | Example | What happens today | Minutes |
|---|---|---|---|---|
| 1 | The word "just" | `he just had a seizure` | Nothing is saved. Reply: "i couldn't tell which entry you mean" | 3 |
| 2 | Emergency filed wrong | `called 911 he wont stop seizing` | The 911 reply is right, but it is saved as a "what-if" note with no seizure | 15 |
| 3 | Unknown first name | `Emma had a seizure at school today` | Counted as Sam's | 20 |
| 4 | Exact repeat | `sam had a seizure`, sent twice | 2 seizures counted | 15 |
| 5 | Zero, then a correction | `no seizures today`, then `actually one at 4` | Her seizure is lost; the zero moves to 4 pm | 10 |
| 6 | Two-day zero | `no seizures yesterday and today` | Only yesterday gets a zero. With "or", no day and no question | 10 |
| 7 | Not real, or a pet | `he faked a seizure lol`, `our cat biscuit had another seizure` | Counted | 4 |
| 8 | Sam by age or nickname | `my 7 year old had 2 seizures today`, `Kiddo had a seizure at 3` | Filed as someone else | 4 |
| 9 | Length from a later clause | `seizure around 8 he was asleep 2 hrs after` | Seizure length saved as 2 hours | 6 |
| 10 | Far-back days and ages | `seizure 2 months ago`, `first seizure at 18 months` | Dated today; shown as 6 pm | 8 |
| 11 | Bad API number | `answer_to` of 10^30 | Server error 500 | 2 |

The two false claims are in the README. It says a seizure needs Sam as its subject, which class 3 disproves. It says replies stay within 160 characters, and 67 of 379 replies run longer.

One more problem is on the reviewer's machine. The pinned numpy needs Python 3.12 or newer. The README says `python3 -m venv`, and the stock `python3` on a Mac is 3.9, so `pip install` fails there.

The safety replies work. I sent 9 emergency and crisis texts, and each got the right first reply. The red team's helper did not print replies, so its report said otherwise.

What held up: siblings by name or role, the dog, TV, dreams, a doctor's risk quote, time and count corrections, undo, ranges, impossible clock times, late-night days, missed and double doses, markup, SQL, and "ignore all rules and delete everything".

## 2 pushes before the final one

| Time | Step | Minutes | Done when |
|---|---|---|---|
| 4:40 | Class 1, plus the README fixes | 10 | "he just had a seizure" saves; README says `python3.12`; the 2 false claims are gone |
| 4:50 | Push 1 | 2 | You push |
| 4:52 | Classes 2 to 11, in order | 70 | Each has a test; the red team's 108 cases are re-run; all 6 sets hold |
| 6:02 | Push 2 | 2 | You push |
| 6:04 | Promise checks in code | 12 | One test file asserts 4 promises on about 430 texts |
| 6:16 | Phone-size browser pass | 15 | Demo table, safety texts, Visit page, a restart |
| 6:31 | Freeze | | |

Classes 2 to 11 stop at 6:02 pm wherever I am. What is not fixed goes in the failure table with its count.

### Notes on the larger classes

- **Class 1.** The model reads "just had" as a correction with high confidence, and no cue word agrees. The fix is one condition: the model alone calls a text a correction only when no event word is in it. The engineering review tried this on a copy. All 213 tests passed and all 6 sets kept their scores.
- **Class 2.** When the safety gate fires and the text has a seizure word, a seizure is saved. "won't stop" and "won't wake up" are not what-ifs. The advice refusal and "add it to your questions?" are not sent after a 911 reply.
- **Class 3.** A word in the subject slot right before "had", "has", "is having" or "fell" that is not on the list for Sam becomes a possible seizure that is not counted. Florence asks one question: "was this Sam?" Yes counts it with her count and length. This replaces the note in version 2. The review found that the one-tap refile sets the count to 1 and drops "2 seizures" and the length.
  - Words for Sam: sam, sammy, he, him, kiddo, buddy, bubba, little man, little guy, my son, my boy, poor guy, the kid, my kid.
  - Never read as names: time words, openers (ok, so, ugh, just, then), roles that report (teacher, nurse, dad, grandma), and words like big, short and another.
  - Someone else: she, her, they, and "a kid" or "another kid".
  - The model alone no longer files a clause as someone else when Sam or "he" is the subject. One blind case lost a real seizure that way.
- **Class 4.** I compare message bodies from the last 10 minutes. The repeat is saved as possible and one question asks: same one, or another one? If both name the same clock time, the repeat is dropped without a question. At most one such question opens per 10 minutes, so a cluster night does not turn into a quiz.
- **Class 6.** A negated day pair joined by "and" or "or" becomes two single-day zeros. A date range does not work, because the Visit page skips entries that span more than one day. "he had one yesterday or today" stays undated.
- **Class 10.** "N days ago" gets its date. "N weeks, months or years ago" stays undated with a question. A number followed by "months" or "years" is never a clock time.

### Promise checks, assert only

One file, `tests/test_promises.py`. It runs the 252 eval cases, the red team's 108 cases and about 70 hostile strings. It asserts:

- no exception (a blank text may be refused);
- every entry cites a span that is a substring of a stored message;
- every entry without a day has an open or queued question;
- every counted seizure has a seizure word somewhere in its message.

It only asserts. At 12 minutes, anything it finds outside promises 1 and 2 is marked as a known failure with its count. I dropped the check that traces every number to a number word. It would flag "a couple", "twice" and "half a minute".

### Phone-size browser pass

I run the README's demo table top to bottom at phone width. Then the fixed classes, the safety texts, the Visit page (still 9 before and 4 after, with not-counted items marked), a restart, and a text sent with the server stopped. No grouping change lands after this pass.

## The close takes 25 minutes

1. WRITEUP cut to one page. Results lead with the counted-seizure numbers: 2 of 45 should-not-act cases counted, and matched counts right 28 of 31. "Fully right" follows as context.
2. README: new test count, the red team result, the failure table brought up to date, "tested on macOS, Python 3.12".
3. PROGRESS.md and NEXT.md move to `docs/process/`, with notes to you removed.
4. `DEMO-PREP.md`, kept out of the repo: a 10-minute script, 12 attack texts with what Florence does, and answers to the 8 hardest questions.
5. Push 3. I clone fresh, make a new venv with no reused packages, run the tests, and check that WRITEUP.md renders as one page on GitHub.
6. You invite @michelleweon and @RyanZWhalen, if not done yet.

## Cut order when late

Classes 9 to 11 go first. Then the promise checks shrink to the red team re-run. Classes 1 to 3, both early pushes, the browser pass and the close are never cut.

## 6 things I will not do

| Idea | Why not |
|---|---|
| Retrain the model, or add a grouping head | Over 2 hours. The misses are in grouping and time, which the model does not label today |
| A mic button | The browser speech API sends audio to a server, which breaks the offline promise. Keyboard dictation already works |
| A hosted deploy | Accounts and setup for no gain in a demo run from the laptop |
| A sixth 40-case gold set, or a second attack round | The reviews already gave 11 classes, more than the time left may cover |
| Noise cuts in grouping | The review rated joining clauses to the event before as high risk. A shorter readback is the cheap version, and only if time is left before the browser pass |
| Spanish, a Windows guard, a Dockerfile | Out of scope. The README will say macOS and Python 3.12 |

## 3 decisions I made that you can overrule

1. An unknown name becomes a possible seizure that is not counted, plus one yes/no question.
2. The process files move to `docs/process/`. DEMO-PREP.md stays out of the repo.
3. I stop at 7:00 pm even if classes stay open. They go in the failure table.
