"""Score the exported reader (and the cue-list baseline, if present) on the held-out sets.

    .venv/bin/python -m ml.eval_reader                 # dev only
    .venv/bin/python -m ml.eval_reader --sets dev test  # both
    .venv/bin/python -m ml.eval_reader --latency        # CPU latency for a batch of 5 clauses

Prints per-head accuracy, the top confusion pairs, and every miss.
"""
from __future__ import annotations

import argparse
import collections
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

HEADS = ("kind", "status", "intent")


def load(name):
    return [json.loads(line) for line in open(ROOT / "evals" / f"reader_{name}.jsonl")]


def score(preds, rows):
    acc = {h: round(sum(p[h] == r[h] for p, r in zip(preds, rows)) / len(rows), 4) for h in HEADS}
    acc["all3"] = round(sum(all(p[h] == r[h] for h in HEADS) for p, r in zip(preds, rows)) / len(rows), 4)
    conf = {h: collections.Counter((r[h], p[h]) for p, r in zip(preds, rows) if p[h] != r[h]) for h in HEADS}
    misses = [(r, p) for p, r in zip(preds, rows) if any(p[h] != r[h] for h in HEADS)]
    return {"acc": acc, "conf": conf, "misses": misses}


def cue_baseline():
    try:
        from florence.cues import cue_predict  # type: ignore
    except Exception:
        return None
    return cue_predict


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sets", nargs="+", default=["dev"])
    ap.add_argument("--model-dir", default=None)
    ap.add_argument("--latency", action="store_true")
    ap.add_argument("--quiet", action="store_true", help="no miss list")
    args = ap.parse_args()

    from florence.reader_model import ClauseModel

    m = ClauseModel.load(args.model_dir)
    if m is None:
        raise SystemExit("model files missing or broken")
    cue = cue_baseline()
    print(f"model {m.version}" + ("" if cue else "  (florence.cues not found: cue baseline skipped)"))
    import hashlib

    now = hashlib.sha1((ROOT / "florence/clauses.py").read_bytes()).hexdigest()[:12]
    if m.meta.get("splitter_sha1") not in (None, now):
        print(f"WARNING: florence/clauses.py changed since the training data was cut "
              f"({m.meta.get('splitter_sha1')} -> {now}); regenerate and retrain")

    table = []
    for name in args.sets:
        rows = load(name)
        preds = m.predict([(r["clause"], r["turn"]) for r in rows])
        res = score(preds, rows)
        table.append((name, "model", res["acc"]))
        if cue:
            cp = []
            for r in rows:
                try:
                    out = cue(r["clause"], r["turn"])
                    cp.append({h: out.get(h) for h in HEADS})
                except Exception:
                    cp.append({h: None for h in HEADS})
            table.append((name, "cues", score(cp, rows)["acc"]))
        print(f"\n== {name} ({len(rows)} clauses)")
        for h in HEADS:
            top = ", ".join(f"{g}->{p} x{c}" for (g, p), c in res["conf"][h].most_common(6))
            print(f"  {h:6} confusions: {top or '-'}")
        if not args.quiet:
            print(f"  misses ({len(res['misses'])}):")
            for r, p in res["misses"]:
                diff = " ".join(f"{h}:{r[h]}->{p[h]}({p[h + '_p']:.2f})" for h in HEADS if p[h] != r[h])
                print(f"   {r['id']:8} {r['clause'][:60]!r:64} {diff}")

    print(f"\n{'set':6} {'reader':7} {'kind':>6} {'status':>7} {'intent':>7} {'all3':>6}")
    for name, who, a in table:
        print(f"{name:6} {who:7} {a['kind']:6.1%} {a['status']:7.1%} {a['intent']:7.1%} {a['all3']:6.1%}")

    if args.latency:
        pairs = [("2 short seizures before school", "rough morning, 2 short seizures before school, slept badly, ate fine"),
                 ("rough morning", "rough morning, 2 short seizures before school, slept badly, ate fine"),
                 ("slept badly", "rough morning, 2 short seizures before school, slept badly, ate fine"),
                 ("ate fine", "rough morning, 2 short seizures before school, slept badly, ate fine"),
                 ("that was a fall not a seizure", "that was a fall not a seizure")]
        for _ in range(5):
            m.predict(pairs)
        ts = []
        for _ in range(50):
            t = time.perf_counter()
            m.predict(pairs)
            ts.append((time.perf_counter() - t) * 1000)
        ts.sort()
        print(f"\nlatency, batch of 5 clauses, CPU: median {statistics.median(ts):.1f} ms, p95 {ts[int(.95 * len(ts))]:.1f} ms")


if __name__ == "__main__":
    main()
