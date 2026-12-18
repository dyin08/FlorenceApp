"""Fine-tune MiniLM with three heads on the generated clauses.

    HF_HUB_OFFLINE=1 .venv/bin/python -m ml.train --data ml/.work/data.jsonl --out ml/.work/reader.pt

Encoder: all-MiniLM-L6-v2. Pooling: mean over the clause tokens (segment A)
concatenated with mean over the whole pair. Dropout, then three linear heads.
Loss: summed cross-entropy with light label smoothing. Validation: 5% of
generated turns (by turn id) plus the hand-written dev set.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import sys
import time
from pathlib import Path

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

import numpy as np  # noqa: E402
import torch  # noqa: E402
import torch.nn as nn  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from florence.reader_model import encode, make_tokenizer  # noqa: E402
from ml.generate import INTENT_LABELS, KINDS, STATUSES  # noqa: E402

BASE = Path(os.environ.get("FLORENCE_BASE_MODEL", str(Path.home() / ".cache/huggingface/hub/models--sentence-transformers--all-MiniLM-L6-v2/snapshots/1110a243fdf4706b3f48f1d95db1a4f5529b4d41")))
LABELS = {"kind": KINDS, "status": STATUSES, "intent": INTENT_LABELS}
HEADS = ("kind", "status", "intent")
MAX_LEN = 96


class Reader(nn.Module):
    def __init__(self, base: str | Path, dropout: float = 0.1):
        super().__init__()
        from ml.minilm import MiniLM

        self.enc = MiniLM.from_pretrained(base)
        h = self.enc.hidden_size
        self.drop = nn.Dropout(dropout)
        self.kind = nn.Linear(2 * h, len(KINDS))
        self.status = nn.Linear(2 * h, len(STATUSES))
        self.intent = nn.Linear(2 * h, len(INTENT_LABELS))

    def forward(self, input_ids, attention_mask, token_type_ids):
        x = self.enc(input_ids, attention_mask, token_type_ids)
        m_all = attention_mask.unsqueeze(-1).to(x.dtype)
        m_a = (attention_mask * (1 - token_type_ids)).unsqueeze(-1).to(x.dtype)
        pa = (x * m_a).sum(1) / m_a.sum(1).clamp(min=1.0)
        pall = (x * m_all).sum(1) / m_all.sum(1).clamp(min=1.0)
        z = self.drop(torch.cat([pa, pall], dim=-1))
        return self.kind(z), self.status(z), self.intent(z)


def load_rows(path):
    return [json.loads(line) for line in open(path)]


def batches(rows, toks, bs, shuffle, rng=None):
    idx = list(range(len(rows)))
    if shuffle:
        rng.shuffle(idx)
    for i in range(0, len(idx), bs):
        chunk = [rows[j] for j in idx[i:i + bs]]
        feeds = encode(toks, [(r["clause"], r["turn"]) for r in chunk], MAX_LEN)
        y = {h: torch.tensor([LABELS[h].index(r[h]) for r in chunk]) for h in HEADS}
        yield {k: torch.from_numpy(v) for k, v in feeds.items()}, y, chunk


@torch.no_grad()
def evaluate(model, rows, toks, device, bs=64):
    model.eval()
    preds = []
    for feeds, _, chunk in batches(rows, toks, bs, False):
        outs = model(**{k: v.to(device) for k, v in feeds.items()})
        for r, *ps in zip(chunk, *[o.argmax(-1).cpu().tolist() for o in outs]):
            preds.append({h: LABELS[h][p] for h, p in zip(HEADS, ps)})
    acc = {h: float(np.mean([p[h] == r[h] for p, r in zip(preds, rows)])) for h in HEADS}
    acc["all"] = float(np.mean([all(p[h] == r[h] for h in HEADS) for p, r in zip(preds, rows)]))
    model.train()
    return acc, preds


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(ROOT / "ml/.work/data.jsonl"))
    ap.add_argument("--dev", default=str(ROOT / "evals/reader_dev.jsonl"))
    ap.add_argument("--out", default=str(ROOT / "ml/.work/reader.pt"))
    ap.add_argument("--epochs", type=int, default=4)
    ap.add_argument("--bs", type=int, default=32)
    ap.add_argument("--lr", type=float, default=6e-5)
    ap.add_argument("--head_lr", type=float, default=5e-4)
    ap.add_argument("--smooth", type=float, default=0.05)
    ap.add_argument("--seed", type=int, default=13)
    args = ap.parse_args()

    torch.manual_seed(args.seed)
    rng = random.Random(args.seed)
    device = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
    toks = make_tokenizer(BASE / "tokenizer.json", MAX_LEN)

    rows = load_rows(args.data)
    tids = sorted({r["tid"] for r in rows})
    val_t = set(random.Random(0).sample(tids, max(1, len(tids) // 20)))
    train = [r for r in rows if r["tid"] not in val_t]
    val = [r for r in rows if r["tid"] in val_t]
    dev = load_rows(args.dev)
    print(f"train {len(train)}  val {len(val)}  dev {len(dev)}  device {device}")

    model = Reader(BASE).to(device)
    head_params = [p for n, p in model.named_parameters() if not n.startswith("enc.")]
    enc_params = [p for n, p in model.named_parameters() if n.startswith("enc.")]
    opt = torch.optim.AdamW([{"params": enc_params, "lr": args.lr}, {"params": head_params, "lr": args.head_lr}],
                            weight_decay=0.01)
    steps = args.epochs * math.ceil(len(train) / args.bs)
    warm = int(0.06 * steps)
    sched = torch.optim.lr_scheduler.LambdaLR(
        opt, lambda s: (s + 1) / max(1, warm) if s < warm else max(0.0, (steps - s) / max(1, steps - warm)))
    loss_fn = nn.CrossEntropyLoss(label_smoothing=args.smooth)

    step, t0 = 0, time.time()
    model.train()
    for ep in range(args.epochs):
        run = 0.0
        for feeds, y, _ in batches(train, toks, args.bs, True, rng):
            outs = model(**{k: v.to(device) for k, v in feeds.items()})
            loss = sum(loss_fn(o, y[h].to(device)) for o, h in zip(outs, HEADS))
            opt.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            sched.step()
            step += 1
            run = 0.98 * run + 0.02 * loss.item() if step > 1 else loss.item()
            if step % 200 == 0:
                print(f"ep {ep} step {step}/{steps} loss {run:.3f} {time.time() - t0:.0f}s", flush=True)
        va, _ = evaluate(model, val, toks, device)
        da, _ = evaluate(model, dev, toks, device)
        print(f"== epoch {ep}: val " + " ".join(f"{k}={v:.3f}" for k, v in va.items())
              + " | dev " + " ".join(f"{k}={v:.3f}" for k, v in da.items()), flush=True)

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    torch.save({"state_dict": model.state_dict(), "labels": LABELS, "val": va, "dev": da,
                "data": str(args.data)}, args.out)
    print(f"saved {args.out} in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
