"""Export the trained reader to ONNX, quantize to int8, and check both.

    .venv/bin/python -m ml.export --ckpt ml/.work/reader.pt            # dev metrics only
    .venv/bin/python -m ml.export --ckpt ml/.work/reader.pt --final    # also scores the test set

Writes florence/model/{reader.onnx, tokenizer.json, labels.json}. The fp32
graph stays in ml/.work/. Checks: fp32 ONNX logits match torch, and int8 argmax
agrees with fp32 on at least 99% of dev and test clauses (agreement uses no labels).
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

os.environ.setdefault("HF_HUB_OFFLINE", "1")

import numpy as np  # noqa: E402
import torch  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from florence.reader_model import ClauseModel, encode, make_tokenizer  # noqa: E402
from ml.train import BASE, HEADS, LABELS, MAX_LEN, Reader  # noqa: E402

OUT = ROOT / "florence/model"
WORK = ROOT / "ml/.work"


class Wrapped(torch.nn.Module):
    def __init__(self, m):
        super().__init__()
        self.m = m

    def forward(self, input_ids, attention_mask, token_type_ids):
        return self.m(input_ids, attention_mask, token_type_ids)


def rows(name):
    return [json.loads(line) for line in open(ROOT / "evals" / f"{name}.jsonl")]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", default=str(WORK / "reader.pt"))
    ap.add_argument("--data", default=str(WORK / "data.jsonl"))
    ap.add_argument("--final", action="store_true", help="score the test set into labels.json")
    args = ap.parse_args()

    ck = torch.load(args.ckpt, map_location="cpu", weights_only=False)
    model = Reader(BASE)
    model.load_state_dict(ck["state_dict"])
    model.eval()
    wrapped = Wrapped(model).eval()

    toks = make_tokenizer(BASE / "tokenizer.json", MAX_LEN)
    dev, test = rows("reader_dev"), rows("reader_test")
    pairs = [(r["clause"], r["turn"]) for r in dev + test]
    feeds = encode(toks, pairs, MAX_LEN)

    fp32 = WORK / "reader_fp32.onnx"
    sample = encode(toks, pairs[:2], MAX_LEN)
    with torch.no_grad():
        torch.onnx.export(
            wrapped, tuple(torch.from_numpy(sample[k]) for k in ("input_ids", "attention_mask", "token_type_ids")),
            str(fp32), dynamo=False, opset_version=17,
            input_names=["input_ids", "attention_mask", "token_type_ids"],
            output_names=["kind_logits", "status_logits", "intent_logits"],
            dynamic_axes={k: {0: "batch", 1: "seq"} for k in ("input_ids", "attention_mask", "token_type_ids")}
            | {k: {0: "batch"} for k in ("kind_logits", "status_logits", "intent_logits")},
        )

    import onnxruntime as ort
    from onnxruntime.quantization import QuantType, quantize_dynamic

    s32 = ort.InferenceSession(str(fp32), providers=["CPUExecutionProvider"])
    o32 = s32.run(None, feeds)
    with torch.no_grad():
        ot = [t.numpy() for t in wrapped(*(torch.from_numpy(feeds[k]) for k in ("input_ids", "attention_mask", "token_type_ids")))]
    diff = max(float(np.abs(a - b).max()) for a, b in zip(o32, ot))
    print(f"fp32 onnx vs torch: max abs logit diff {diff:.2e}")
    assert diff < 1e-3, diff

    # Build everything in a staging folder on the same filesystem, check it, then os.replace() each file
    # into florence/model/ (labels.json last) so a running app never loads a half-written model.
    OUT.mkdir(parents=True, exist_ok=True)
    stage = OUT / ".staging"
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir()
    int8 = stage / "reader.onnx"
    import onnx

    matmuls = [n.name for n in onnx.load(str(fp32)).graph.node if n.op_type == "MatMul"]
    # Try all-int8 first; if argmax drifts, keep the most sensitive layers (the first, then the last) in fp32.
    # Agreement is label-free (fp32 vs int8 argmax), so checking it on test does not tune on test labels.
    candidates = [("all int8", []),
                  ("layer 0 fp32", [n for n in matmuls if "layer.0/" in n]),
                  ("layers 0,5 fp32", [n for n in matmuls if "layer.0/" in n or "layer.5/" in n])]
    nd = len(dev)
    ids = [r["id"] for r in dev + test]
    for qname, excl in candidates:
        quantize_dynamic(str(fp32), str(int8), weight_type=QuantType.QInt8, op_types_to_quantize=["MatMul", "Gather"],
                         per_channel=True, reduce_range=True, nodes_to_exclude=excl)
        o8 = ort.InferenceSession(str(int8), providers=["CPUExecutionProvider"]).run(None, feeds)
        agree = {}
        for name, sl in (("dev", slice(0, nd)), ("test", slice(nd, None))):
            agree[name] = {h: round(float(np.mean(a[sl].argmax(-1) == b[sl].argmax(-1))), 4)
                           for h, a, b in zip(HEADS, o32, o8)}
        worst = min(min(v.values()) for v in agree.values())
        print(f"quantization '{qname}': " + " | ".join(f"{k} " + " ".join(f"{h}={x:.3f}" for h, x in v.items())
                                                      for k, v in agree.items()))
        if worst >= 0.99:
            break
    for h, a, b in zip(HEADS, o32, o8):
        for i in np.nonzero(a.argmax(-1) != b.argmax(-1))[0]:
            print(f"  int8/fp32 disagree {ids[i]} {h}: fp32={LABELS[h][a[i].argmax()]} int8={LABELS[h][b[i].argmax()]}")
    assert worst >= 0.99, "int8 drifts from fp32 on more than 1% of held-out clauses"
    print(f"reader.onnx {int8.stat().st_size / 1e6:.1f} MB (fp32 {fp32.stat().st_size / 1e6:.1f} MB)")

    shutil.copy(BASE / "tokenizer.json", stage / "tokenizer.json")
    data_hash = hashlib.sha1(Path(args.data).read_bytes()).hexdigest()[:8] if Path(args.data).exists() else "nodata"
    meta = {**LABELS, "max_len": MAX_LEN, "pair_input": True, "base_model": "all-MiniLM-L6-v2",
            "pooling": "mean(clause tokens) ++ mean(all tokens)",
            "quantization": f"dynamic int8 per-channel (MatMul, Gather), {qname}",
            "version": f"{dt.date.today():%Y%m%d}-{data_hash}",
            # Training clauses come from this exact splitter; if clauses.py changes, regenerate and retrain.
            "splitter_sha1": (json.loads(Path(args.data + ".meta.json").read_text())["splitter_sha1"]
                              if Path(args.data + ".meta.json").exists() else "unknown"),
            "metrics": {"int8_vs_fp32_argmax_agreement": agree}}
    (stage / "labels.json").write_text(json.dumps(meta, indent=1))

    m = ClauseModel.load(stage)
    assert m is not None, "ClauseModel failed to load the exported files"
    from ml.eval_reader import score

    meta["metrics"]["dev"] = score(m.predict([(r["clause"], r["turn"]) for r in dev]), dev)["acc"]
    meta["metrics"]["synthetic_val"] = {h: round(v, 4) for h, v in ck.get("val", {}).items()}
    if args.final:
        meta["metrics"]["test"] = score(m.predict([(r["clause"], r["turn"]) for r in test]), test)["acc"]
    meta["onnx_sha256"] = hashlib.sha256(int8.read_bytes()).hexdigest()
    (stage / "labels.json").write_text(json.dumps(meta, indent=1))
    del m

    for name in ("reader.onnx", "tokenizer.json", "labels.json"):  # labels.json last
        os.replace(stage / name, OUT / name)
    stage.rmdir()
    final = OUT / "reader.onnx"
    print(json.dumps(meta["metrics"], indent=1))
    print(f"version {meta['version']}")
    print(f"published {final} sha256 {hashlib.sha256(final.read_bytes()).hexdigest()} "
          f"mtime {dt.datetime.fromtimestamp(final.stat().st_mtime).isoformat(timespec='seconds')}")


if __name__ == "__main__":
    main()
