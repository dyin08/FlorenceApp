"""Clause classifier: a fine-tuned MiniLM run through onnxruntime.

Run time needs only numpy, onnxruntime and tokenizers. The model reads a
sentence pair (the clause, then the whole turn) and returns three softmax heads:
kind, status and intent. It labels text; it never writes any.

    m = ClauseModel.load()            # None if the files are missing or broken
    m.predict([("2 short seizures before school", "rough morning, 2 short seizures before school")])
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

import numpy as np

MODEL_DIR = Path(__file__).resolve().parent / "model"
BATCH = 32


def make_tokenizer(path: str | Path, max_len: int = 96):
    """The base WordPiece tokenizer set up exactly as in training."""
    from tokenizers import Tokenizer

    pair = Tokenizer.from_file(str(path))
    pair.no_padding()
    pair.enable_truncation(max_length=max_len, strategy="only_second")
    # Fallback for the rare clause that alone fills the window.
    both = Tokenizer.from_file(str(path))
    both.no_padding()
    both.enable_truncation(max_length=max_len, strategy="longest_first")
    return pair, both


def encode(toks, pairs: list[tuple[str, str]], max_len: int = 96) -> dict[str, np.ndarray]:
    """Tokenize (clause, turn) pairs into padded int64 arrays."""
    pair, both = toks
    encs = []
    for a, b in pairs:
        a, b = a or "", b or ""
        try:
            e = pair.encode(a, b)
        except Exception:
            e = both.encode(a, b)
        if len(e.ids) > max_len:
            e = both.encode(a, b)
        encs.append(e)
    n = max(len(e.ids) for e in encs)
    ids = np.zeros((len(encs), n), dtype=np.int64)
    mask = np.zeros((len(encs), n), dtype=np.int64)
    tt = np.zeros((len(encs), n), dtype=np.int64)
    for i, e in enumerate(encs):
        k = len(e.ids)
        ids[i, :k] = e.ids
        mask[i, :k] = e.attention_mask
        tt[i, :k] = e.type_ids
    return {"input_ids": ids, "attention_mask": mask, "token_type_ids": tt}


def _softmax(x: np.ndarray) -> np.ndarray:
    x = x - x.max(axis=-1, keepdims=True)
    e = np.exp(x)
    return e / e.sum(axis=-1, keepdims=True)


class ClauseModel:
    HEADS = ("kind", "status", "intent")

    def __init__(self, session, toks, labels: dict):
        self._session = session
        self._toks = toks
        self._lock = threading.Lock()
        self.labels = {h: list(labels[h]) for h in self.HEADS}
        self.max_len = int(labels.get("max_len", 96))
        self.version: str = str(labels.get("version", "unknown"))
        self.meta = labels

    @classmethod
    def load(cls, model_dir: str | Path | None = None) -> "ClauseModel | None":
        d = Path(model_dir) if model_dir else MODEL_DIR
        try:
            import onnxruntime as ort

            labels = json.loads((d / "labels.json").read_text())
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 2
            opts.inter_op_num_threads = 1
            opts.log_severity_level = 3
            session = ort.InferenceSession(str(d / "reader.onnx"), opts, providers=["CPUExecutionProvider"])
            toks = make_tokenizer(d / "tokenizer.json", int(labels.get("max_len", 96)))
            m = cls(session, toks, labels)
            m.predict([("ok", "ok")])  # fail here, not on the first real text
            return m
        except Exception as exc:  # noqa: BLE001
            # the app still runs on the cue lists; the header pill says "rules only" and this line says why
            import sys
            print(f"florence: reader model not loaded ({type(exc).__name__}: {exc}); running on rules only", file=sys.stderr)
            return None

    def predict(self, pairs: list[tuple[str, str]]) -> list[dict]:
        out: list[dict] = []
        for i in range(0, len(pairs), BATCH):
            chunk = pairs[i:i + BATCH]
            with self._lock:  # tokenizer objects are shared; inference itself is thread-safe
                feeds = encode(self._toks, chunk, self.max_len)
            logits = self._session.run(["kind_logits", "status_logits", "intent_logits"], feeds)
            probs = [_softmax(np.asarray(x, dtype=np.float64)) for x in logits]
            for r in range(len(chunk)):
                row: dict = {}
                for h, p in zip(self.HEADS, probs):
                    labs = self.labels[h]
                    j = int(p[r].argmax())
                    row[h] = labs[j]
                    row[f"{h}_p"] = float(p[r, j])
                    row[f"{h}_probs"] = {lab: float(p[r, k]) for k, lab in enumerate(labs)}
                out.append(row)
        return out
