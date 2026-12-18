"""A plain-torch BERT encoder that loads the all-MiniLM-L6-v2 weights.

Written out by hand so training and ONNX export do not depend on the
transformers package (its import chain pulls a scipy that is broken against
this venv's numpy). Parameter names match the safetensors file exactly.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import torch
import torch.nn as nn
import torch.nn.functional as F


class _SelfAttn(nn.Module):
    def __init__(self, h):
        super().__init__()
        self.query, self.key, self.value = nn.Linear(h, h), nn.Linear(h, h), nn.Linear(h, h)


class _AttnOut(nn.Module):
    def __init__(self, h, eps):
        super().__init__()
        self.dense = nn.Linear(h, h)
        self.LayerNorm = nn.LayerNorm(h, eps=eps)


class _Attention(nn.Module):
    def __init__(self, h, eps):
        super().__init__()
        self.self = _SelfAttn(h)
        self.output = _AttnOut(h, eps)


class _Inter(nn.Module):
    def __init__(self, h, i):
        super().__init__()
        self.dense = nn.Linear(h, i)


class _Out(nn.Module):
    def __init__(self, i, h, eps):
        super().__init__()
        self.dense = nn.Linear(i, h)
        self.LayerNorm = nn.LayerNorm(h, eps=eps)


class _Layer(nn.Module):
    def __init__(self, cfg):
        super().__init__()
        h, eps = cfg["hidden_size"], cfg["layer_norm_eps"]
        self.n_heads = cfg["num_attention_heads"]
        self.attention = _Attention(h, eps)
        self.intermediate = _Inter(h, cfg["intermediate_size"])
        self.output = _Out(cfg["intermediate_size"], h, eps)
        self.drop = nn.Dropout(cfg["hidden_dropout_prob"])
        self.attn_drop = nn.Dropout(cfg["attention_probs_dropout_prob"])

    def forward(self, x, bias):
        b, n, h = x.shape
        d = h // self.n_heads
        sa = self.attention.self

        def heads(t):
            return t.view(b, n, self.n_heads, d).transpose(1, 2)

        q, k, v = heads(sa.query(x)), heads(sa.key(x)), heads(sa.value(x))
        att = torch.matmul(q, k.transpose(-1, -2)) / math.sqrt(d) + bias
        att = self.attn_drop(att.softmax(-1))
        ctx = torch.matmul(att, v).transpose(1, 2).reshape(b, n, h)
        x = self.attention.output.LayerNorm(x + self.drop(self.attention.output.dense(ctx)))
        y = self.output.dense(F.gelu(self.intermediate.dense(x)))
        return self.output.LayerNorm(x + self.drop(y))


class _Embeddings(nn.Module):
    def __init__(self, cfg):
        super().__init__()
        h = cfg["hidden_size"]
        self.word_embeddings = nn.Embedding(cfg["vocab_size"], h, padding_idx=0)
        self.position_embeddings = nn.Embedding(cfg["max_position_embeddings"], h)
        self.token_type_embeddings = nn.Embedding(cfg["type_vocab_size"], h)
        self.LayerNorm = nn.LayerNorm(h, eps=cfg["layer_norm_eps"])
        self.drop = nn.Dropout(cfg["hidden_dropout_prob"])

    def forward(self, ids, tt):
        pos = torch.arange(ids.shape[1], device=ids.device).unsqueeze(0)
        e = self.word_embeddings(ids) + self.position_embeddings(pos) + self.token_type_embeddings(tt)
        return self.drop(self.LayerNorm(e))


class _Encoder(nn.Module):
    def __init__(self, cfg):
        super().__init__()
        self.layer = nn.ModuleList([_Layer(cfg) for _ in range(cfg["num_hidden_layers"])])


class MiniLM(nn.Module):
    def __init__(self, cfg: dict):
        super().__init__()
        self.config = cfg
        self.hidden_size = cfg["hidden_size"]
        self.embeddings = _Embeddings(cfg)
        self.encoder = _Encoder(cfg)

    @classmethod
    def from_pretrained(cls, path: str | Path) -> "MiniLM":
        from safetensors.torch import load_file

        path = Path(path)
        m = cls(json.loads((path / "config.json").read_text()))
        sd = {k: v for k, v in load_file(str(path / "model.safetensors")).items() if not k.startswith("pooler.")
              and k != "embeddings.position_ids"}
        missing, unexpected = m.load_state_dict(sd, strict=False)
        assert not missing and not unexpected, (missing, unexpected)
        return m

    def forward(self, input_ids, attention_mask, token_type_ids):
        x = self.embeddings(input_ids, token_type_ids)
        bias = (1.0 - attention_mask[:, None, None, :].to(x.dtype)) * -1e4
        for layer in self.encoder.layer:
            x = layer(x, bias)
        return x
