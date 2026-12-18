"""Calibration metrics and post-hoc temperature scaling for decision models.

The Laya model card reports that its checkpoints ship over-confident until one temperature per
(question type, option count) is refitted on the user's own data. ``fit_temperature`` does that.
"""

from __future__ import annotations

from typing import Callable, Sequence

import torch
from torch import Tensor

from gamestack.core import GameEnv
from gamestack.rl.policy import LogitPolicy, masked_logits, options_of, policy_logits
from gamestack.rl.rollout import prompt_of


@torch.no_grad()
def predict_probs(policy: LogitPolicy, env_fn: Callable[[], GameEnv], seeds: Sequence[int]) -> tuple[Tensor, Tensor]:
    """Logits (legal-masked) and true labels on ``seeds``. Needs ``info['label']`` from ``reset``."""
    prompts, legal, labels, names = [], [], [], []
    for s in seeds:
        env = env_fn()
        _, info = env.reset(seed=s)
        prompts.append(prompt_of(env)); legal.append(env.legal_actions()); labels.append(info["label"])
        names.append(options_of(env, legal[-1]))
    return masked_logits(policy_logits(policy, prompts, legal, names).float(), legal), torch.tensor(labels)


def ece(probs: Tensor, labels: Tensor, bins: int = 15) -> float:
    conf, pred = probs.max(-1)
    hit = (pred == labels).float()
    edges = torch.linspace(0, 1, bins + 1)
    total = 0.0
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (conf > lo) & (conf <= hi)
        if m.any():
            total += m.float().mean().item() * abs(hit[m].mean().item() - conf[m].mean().item())
    return total


def brier(probs: Tensor, labels: Tensor) -> float:
    onehot = torch.nn.functional.one_hot(labels, probs.shape[-1]).float()
    return ((probs - onehot) ** 2).sum(-1).mean().item()


def nll(probs: Tensor, labels: Tensor) -> float:
    return -probs.gather(-1, labels[:, None]).clamp_min(1e-9).log().mean().item()


def fit_temperature(logits: Tensor, labels: Tensor, lo: float = 1e-2, hi: float = 1e3, iters: int = 60) -> float:
    """Temperature T in [lo, hi] minimising NLL of softmax(logits / T) (non-finite logits = illegal).

    Coarse log-spaced grid, then golden-section refinement around the best point. NLL is unimodal in
    log T for a fixed set of logits, and a bounded 1-D search cannot diverge (LBFGS did: NaN on a
    near-uniform model)."""
    z = logits.masked_fill(~torch.isfinite(logits), -1e9).double()
    y = labels

    def loss(log_t: float) -> float:
        v = torch.nn.functional.cross_entropy(z / float(torch.tensor(log_t).exp()), y).item()
        return v if v == v else float("inf")

    grid = torch.linspace(float(torch.log(torch.tensor(lo))), float(torch.log(torch.tensor(hi))), 41).tolist()
    vals = [loss(g) for g in grid]
    i = min(range(len(grid)), key=vals.__getitem__)
    a, b = grid[max(i - 1, 0)], grid[min(i + 1, len(grid) - 1)]
    phi = (5 ** 0.5 - 1) / 2
    c, d = b - phi * (b - a), a + phi * (b - a)
    fc, fd = loss(c), loss(d)
    for _ in range(iters):
        if fc < fd:
            b, d, fd = d, c, fc
            c = b - phi * (b - a)
            fc = loss(c)
        else:
            a, c, fc = c, d, fd
            d = a + phi * (b - a)
            fd = loss(d)
    return min(max(float(torch.tensor((a + b) / 2).exp()), lo), hi)


def selective_accuracy(probs: Tensor, labels: Tensor, risk: float = 0.1) -> dict[str, float]:
    """Abstain when confidence is below the lowest threshold whose answered-set error is <= ``risk``."""
    conf, pred = probs.max(-1)
    hit = (pred == labels).float()
    order = conf.argsort(descending=True)
    cum_err = 1 - hit[order].cumsum(0) / torch.arange(1, len(hit) + 1)
    ok = (cum_err <= risk).nonzero()
    if len(ok) == 0:
        return {"coverage": 0.0, "accuracy": float("nan"), "threshold": 1.0}
    k = int(ok.max()) + 1
    return {"coverage": k / len(hit), "accuracy": float(hit[order][:k].mean()), "threshold": float(conf[order][k - 1])}
