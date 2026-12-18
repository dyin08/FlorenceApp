# Clause reader: notes

A fine-tuned all-MiniLM-L6-v2 (22M parameters) that labels one clause at a time with three heads. It runs offline through onnxruntime (int8, 22.9 MB) and never writes text.

## Commands

```
.venv/bin/python -m ml.build_evals                         # writes evals/reader_{dev,test}.jsonl from the hand-written lists
.venv/bin/python -m ml.generate --turns 13000 --seed 7     # ml/.work/data.jsonl, 32,711 clauses
HF_HUB_OFFLINE=1 .venv/bin/python -m ml.train --epochs 4   # ml/.work/reader.pt (MPS, ~15 min)
.venv/bin/python -m ml.export --final                      # florence/model/{reader.onnx,tokenizer.json,labels.json}
.venv/bin/python -m ml.eval_reader --sets dev test --latency
```

## Contract

Input is a pair: segment A is the clause as `split_clauses` returns it, segment B is the whole turn (messages after `clean_text`, joined with one space). Base WordPiece tokenizer, max length 96, truncation `only_second` (falls back to `longest_first` if the clause alone fills the window). ONNX inputs `input_ids`, `attention_mask`, `token_type_ids` (int64, dynamic batch and sequence); outputs `kind_logits`, `status_logits`, `intent_logits`. Label order lives in `florence/model/labels.json`.

Pooling is mean over the clause tokens (segment A) concatenated with mean over all tokens, then dropout and three linear heads. The encoder is a hand-written torch BERT (`ml/minilm.py`) loading the MiniLM safetensors; it matches the reference BertModel to 2e-6. Transformers is not used because its import chain pulls a scipy that is broken against this venv's numpy.

## Labels

`kind` is what the clause reports about the child:
- `seizure`: she names it a seizure or uses a seizure word: seizure/sz/fit/convulsion/seizing/absence/staring spell, misspellings included, Spanish "convulsión". Descriptions without those words ("zoned out", "stared off", "twitchy") are `mood_behavior`. Never infer a seizure. "one", "another", "2 more" count as seizure only when the turn already names one.
- `fall`: falls, trips, bumping his head in a fall.
- `sleep`: sleep quality, naps, waking, bedtime.
- `food`: eating, drinking, appetite.
- `mood_behavior`: mood, meltdowns, behavior, sensory overload, odd episodes she does not call seizures. "threw a fit" is a tantrum.
- `illness`: fever, cold, vomiting, rash, infections, being sick, ER/urgent care/hospital.
- `dose_event`: one dose given, missed, late, extra, refused, or rescue medicine given.
- `med_statement`: the regimen: what he takes, starts, stops, dose changes, plans.
- `doctor_question`: a question she wants to bring to the doctor.
- `note`: a real fact about the child that fits none of the above.
- `none`: no fact about the child: fragments carrying only a time, amount or description ("at lunch", "about 2 min", "stiff", "so scary"), chat, requests.

For intent `correct`, kind is the new kind if the clause names one ("that was a fall not a seizure" -> fall), else none. For remove, undo, recall, onepager, advice, chat: kind is none.

`status` (only meaningful for intent log; `happened` for every other intent and for kind none):
- `happened`: it occurred, including when someone else reported it about the child, and when only details are uncertain.
- `did_not_happen`: the event did not occur ("no seizures today", "zero sz", "no nap today"). "didn't sleep well" and "didn't eat much" are happened.
- `unsure`: unsure whether it occurred at all.
- `hypothetical`: conditionals, plans, worries, future.
- `not_about_child`: about someone else, including the parent and figures of speech.
- `old_history`: long ago, not a current log.

`intent`: `log`, `correct`, `remove`, `undo`, `recall`, `onepager`, `advice`, `chat` as in the plan.

### Interpretation choices

- When a clause reports an event about someone other than the child, `kind` keeps the event type and `status` says `not_about_child` ("his sister had a seizure" -> seizure / not_about_child; "i barely slept" -> sleep / not_about_child). This lets the cue check see that the seizure word was understood and deliberately not counted. Parent statements with no event word are `none` (or intent `chat` when it is venting on its own).
- A description fragment inside a seizure report ("stiff", "he was stiff", "eyes rolled back") is `none`; a full clause about an odd episode in a turn that names no seizure is `mood_behavior`.
- "he didn't actually fall" after a saved fall is `remove`, not a `did_not_happen` log.

## Data

The held-out sets were written by hand before any phrase bank: 40 dev clauses and 100 test clauses (`ml/build_evals.py`). The generator never reads them for content; it only drops generated turns that reproduce a held-out turn or a held-out clause of 4+ words (decontamination).

`ml/generate.py` composes turns of 1 to 3 messages from labeled fragments in `ml/banks.py`: event cores by kind and status, plus time, duration, count, description, reaction and "school called" fragments, joined with commas, periods, "and", "then", "but", newlines, dashes, ellipses or nothing. Each fragment is checked to be one clause on its own. Each message is cut with the real `split_clauses`; each clause takes the label of the fragment it overlaps most, an event core beating a detail. Noise: shorthand (abt, w/, b4, 2day, rn, bc, u), dropped apostrophes, typos, dictation slips (to/two, "a sleep", "seizer", spoken "period"), emoji, lower case, sentence case and ALL CAPS. About 38% of event clauses are traps (status other than happened). Non-log intents come from single-message turns and from mixed turns (a log message plus advice, recall, chat, one-pager or a correction).

Training holds out 5% of generated turns for validation; iteration was done against the dev set only. The test set was scored once at the end.

Shipped data (seed 7, 13,000 turns): 32,711 clauses. kind: seizure 5370, fall 1832, sleep 2400, food 1465, mood_behavior 1902, illness 1765, dose_event 1732, med_statement 1538, doctor_question 832, note 1002, none 12873. status: happened 25465, did_not_happen 1283, unsure 1049, hypothetical 1843, not_about_child 1798, old_history 1273. intent: log 26026, correct 1634, remove 620, undo 201, recall 812, onepager 477, advice 1404, chat 1537.

The data depends on `florence/clauses.py`. `ml.generate` records its sha1 next to the data, `ml.export` copies it into `labels.json` as `splitter_sha1`, and `ml.eval_reader` warns when the splitter has changed since. If it changes: rebuild evals, regenerate, retrain, export.

## Results (version 20261218-9c3e5ef1, int8 ONNX)

| Set | Reader | kind | status | intent | all 3 |
|---|---|---|---|---|---|
| dev (40) | model | 95% | 100% | 100% | 95% |
| dev (40) | cue lists | 90% | 92.5% | 95% | 82.5% |
| test (100) | model | 94% | 97% | 97% | 91% |
| test (100) | cue lists | 79% | 86% | 91% | 68% |
| synthetic val (5%) | model | 99.1% | 99.9% | 99.6% | 98.8% |

Dev saturated early (the first run scored 95% all-three), so it stopped being a useful guide. The test set was first scored with the previous model (95 / 97 / 96 / 91, trained on data cut with an older splitter). `florence/clauses.py` then changed (it stopped treating "min." and "hrs." as abbreviations and protected "morning and night"), so the evals were rebuilt (one dev row changed, test unchanged), the data was regenerated and the model retrained with no other change; the numbers above are that model. A later splitter change (14:39) alters 15 of 13,000 generated turns, so the model was not retrained for it; `ml.eval_reader` prints a warning for that reason.

Test misses: pronoun resolved from context ("he had a big tonic clonic" after "my nephew", read as the child); "was in the PICU for a week" lost the old-history status of the clause before it; "hes a mess" read as none; "headbanging again tonight" read as a note (p 0.29); "if it goes over 5 min i give the diastat right" read as a hypothetical dose log, not an advice question; "5 of onfi at night" read as none (p 0.64); "should he get another MRI" after "question for the neuro -" read as advice; "techs were great" read as a note; "whos playing in the game tonight" read as recall. Dev misses: "if he seizes at school tomorrow the nurse has the diastat" read as dose_event (p 0.55); "spit the whole thing out" read as food (p 0.64).

Known behavior to guard in code: the model can label "had one at lunch" as a seizure when no seizure word is in the turn. The cue check must require a seizure word before a count changes. Label smoothing caps probabilities near 0.97, so a low-confidence threshold around 0.8 is reasonable (choose it on dev).

int8 vs fp32 argmax agreement: 100% on dev and test for every head, no disagreeing rows. fp32 ONNX vs torch: max logit difference 1e-5. `reader.onnx` is 22.9 MB; its sha256 is in `labels.json`. CPU latency for `predict` on 5 clauses: about 6 ms median (2 intra-op threads, M3).

`ml.export` builds into `florence/model/.staging/`, loads and scores the staged files with `ClauseModel`, then `os.replace`s reader.onnx, tokenizer.json and labels.json (last) into place, so a running app never sees a half-written model.

`ml/.work/` holds scratch only (data, checkpoint, fp32 graph, logs) and can be deleted; `ml.export` needs `ml/.work/reader.pt`.
