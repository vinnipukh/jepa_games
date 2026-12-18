"""Small reference policies (CPU, seconds to train) for tests, baselines and sanity checks."""

from __future__ import annotations

import torch


def stable_hash(word: str) -> int:
    """Deterministic across runs and machines (Python's ``hash`` is salted)."""
    h = 0
    for c in word:
        h = (h * 131 + ord(c)) % 1_000_003
    return h


class BagOfWords(torch.nn.Module):
    """Hashed bag of words of the text after ``"Text:"`` -> one linear map to action logits.

    Order-blind on purpose: it can learn ``topic`` / ``majority`` / ``ordinal`` but not ``parity``, which
    makes it a useful control for whether a task needs real reading."""

    def __init__(self, n_actions: int, buckets: int = 2048):
        super().__init__()
        self.buckets = buckets
        self.emb = torch.nn.EmbeddingBag(buckets, n_actions, mode="sum")

    def forward(self, prompts):
        ids = [[stable_hash(w) % self.buckets for w in p.split("Text:")[-1].split()] or [0] for p in prompts]
        flat = torch.tensor([i for row in ids for i in row])
        offs = torch.tensor([0] + [len(r) for r in ids[:-1]]).cumsum(0)
        return self.emb(flat, offs)


class EncoderWithHead(torch.nn.Module):
    """Toy stand-in for "pretrained encoder + small decision head" (Laya's shape at miniature scale):
    ``encoder`` = hashed embedding bag to ``dim``, ``head`` = 2-layer MLP to logits. Used to test the
    head-only / LoRA training modes."""

    def __init__(self, n_actions: int, dim: int = 32, buckets: int = 2048):
        super().__init__()
        self.buckets = buckets
        self.encoder = torch.nn.EmbeddingBag(buckets, dim, mode="mean")
        self.head = torch.nn.Sequential(torch.nn.Linear(dim, dim), torch.nn.GELU(), torch.nn.Linear(dim, n_actions))

    def forward(self, prompts):
        ids = [[stable_hash(w) % self.buckets for w in p.split("Text:")[-1].split()] or [0] for p in prompts]
        flat = torch.tensor([i for row in ids for i in row])
        offs = torch.tensor([0] + [len(r) for r in ids[:-1]]).cumsum(0)
        return self.head(self.encoder(flat, offs))
