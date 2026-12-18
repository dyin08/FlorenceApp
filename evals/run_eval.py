"""End-to-end eval: each case runs through the real pipeline into a fresh record, then the
stored rows are scored against hand-written gold rows.

    python evals/run_eval.py            # model + cues (rules only if the model file is missing)
    python evals/run_eval.py --rules    # cue lists alone
    python evals/run_eval.py --file evals/holdout.jsonl
"""
from __future__ import annotations

import json
import sys
import tempfile
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from florence import ingest, reader, record  # noqa: E402
from florence.db import DB  # noqa: E402

TZ = "America/Los_Angeles"
T0 = datetime(2026, 12, 17, 21, 0, tzinfo=ZoneInfo(TZ))
TODAY = date(2026, 12, 17)
CASES = Path(__file__).resolve().parent / "cases.jsonl"


def run_case(db: DB, case: dict) -> tuple[list[dict], list]:
    f = ingest.new_family(db, TZ, now=T0)
    fam = db.q1("SELECT * FROM families WHERE id=?", (f["id"],))
    now = T0
    for i, t in enumerate(case["texts"]):
        now += timedelta(minutes=1)
        ingest.ingest(db, fam, f"{case['id']}-{i}", t, now=now, anchor_override=now)
        ingest.flush(db, fam["id"], now=now)
    entries = record.active_entries(db.conn, fam["id"])
    questions = db.q("SELECT kind FROM pending_questions WHERE family_id=?", (fam["id"],))
    return entries, questions


def day_of(e: dict):
    return None if e["date_start"] is None else (date.fromisoformat(e["date_start"]) - TODAY).days


def count_of(e: dict):
    if e["count_min"] is None:
        return None
    if e["count_max"] is not None and e["count_max"] != e["count_min"]:
        return [e["count_min"], e["count_max"]]
    return e["count_min"]


def match(gold: list[dict], pred: list[dict]) -> list[tuple[dict, dict]]:
    pairs, used = [], set()
    for g in gold:
        cands = [p for p in pred if p["kind"] == g["kind"] and p["entry_id"] not in used]
        # a gold entry is something that counts: a note kept "not counted" is matched only when nothing else fits
        cands.sort(key=lambda p: (bool(p.get("note_reason")), day_of(p) != g.get("day"), p.get("part") != g.get("part")))
        if cands:
            used.add(cands[0]["entry_id"])
            pairs.append((g, cands[0]))
    return pairs


def score(cases: list[dict]) -> dict:
    tally = Counter()
    fields = Counter()
    fields_ok = Counter()
    invented: list[str] = []
    no_act_writes: list[str] = []
    extra_q: list[str] = []
    missed_q: list[str] = []
    fails: list[str] = []
    with tempfile.TemporaryDirectory() as d:
        db = DB(str(Path(d) / "eval.db"))
        for case in cases:
            pred, qs = run_case(db, case)
            gold = case["gold"]
            counted_pred = [p for p in pred if p["kind"] == "seizure" and p["count_min"] != 0 and p["certainty"] == "sure"]
            if case.get("no_act") and counted_pred:
                no_act_writes.append(case["id"])
            pairs = match(gold, pred)
            # what the page would count: notes kept with a "not counted" reason are not entries
            real_pred = [p for p in pred if not p.get("note_reason")]
            tally["gold"] += len(gold)
            tally["pred"] += len(real_pred)
            tally["matched"] += len(pairs)
            ok_case = len(pairs) == len(gold) == len(real_pred)
            for g, p in pairs:
                checks = {"day": day_of(p), "part": p.get("part"), "dur": p.get("duration_s"), "count": count_of(p),
                          "scope": p.get("scope"), "confirmed": p.get("confirmed"), "dose_event": p.get("dose_event")}
                for k, v in checks.items():
                    if k not in g:
                        continue
                    fields[k] += 1
                    if v == g[k]:
                        fields_ok[k] += 1
                    else:
                        ok_case = False
                        if g[k] is None and v is not None:
                            invented.append(f"{case['id']} {k}={v!r}")
                for tag in g.get("tags", []):
                    fields["tags"] += 1
                    if tag in (p.get("tags") or []):
                        fields_ok["tags"] += 1
                    else:
                        ok_case = False
            if case.get("ask") and not qs:
                missed_q.append(case["id"])
            if not case.get("ask") and qs:
                extra_q.append(case["id"])
            if not ok_case:
                got = [(p["kind"], day_of(p), p.get("part"), count_of(p), p.get("duration_s"), p.get("note_reason")) for p in pred]
                fails.append(f"{case['id']} {case['cat']}: {case['texts']} -> {got}")
        db.close()
    return {"cases": len(cases), "entries": dict(tally), "fields": {k: f"{fields_ok[k]}/{fields[k]}" for k in fields},
            "invented": invented, "counted_on_no_act": no_act_writes, "questions_not_in_gold": extra_q,
            "questions_missed": missed_q, "cases_fully_right": len(cases) - len(fails), "fails": fails}


def main():
    rules = "--rules" in sys.argv
    if rules:
        reader.set_model(None)
    m = reader.get_model()
    path = Path(sys.argv[sys.argv.index("--file") + 1]) if "--file" in sys.argv else CASES
    cases = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    print(f"cases: {path.name}")
    res = score(cases)
    label = "rules only" if m is None else "model + cues"
    print(f"reader: {label}")
    print(f"cases fully right: {res['cases_fully_right']} of {res['cases']}")
    e = res["entries"]
    print(f"entries: {e.get('matched', 0)} matched, {e.get('gold', 0)} gold, {e.get('pred', 0)} stored "
          f"(precision {e.get('matched', 0)}/{e.get('pred', 0)}, recall {e.get('matched', 0)}/{e.get('gold', 0)})")
    print("fields: " + ", ".join(f"{k} {v}" for k, v in res["fields"].items()))
    print(f"invented fields: {len(res['invented'])} {res['invented']}")
    print(f"counted seizures on the should-not-act set: {len(res['counted_on_no_act'])} {res['counted_on_no_act']}")
    print(f"questions where gold has none: {res['questions_not_in_gold']}")
    print(f"questions gold expects but missing: {res['questions_missed']}")
    if "-v" in sys.argv:
        print("\n".join(res["fails"]))
    return res


if __name__ == "__main__":
    main()
