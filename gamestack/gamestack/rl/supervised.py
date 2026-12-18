"""Supervised baseline: cross-entropy fine-tuning on the env's true labels.

On one-step tasks with a known label, cross-entropy *is* the expected log score, computed exactly
instead of estimated from sampled rewards. So RL with a proper scoring rule should not be expected to
beat it there; RL earns its place where only a reward is available (bandit feedback, outcomes several
steps later, non-differentiable rewards). Every RL result should be reported next to this baseline.
"""

from __future__ import annotations

from typing import Callable, Sequence

import torch

from gamestack.core import GameEnv
from gamestack.rl.policy import LogitPolicy, masked_logits, options_of, policy_logits
from gamestack.rl.rollout import prompt_of


def labelled_batch(env_fn: Callable[[], GameEnv], seeds: Sequence[int]):
    prompts, legal, labels, names = [], [], [], []
    for s in seeds:
        env = env_fn()
        _, info = env.reset(seed=s)
        prompts.append(prompt_of(env)); legal.append(env.legal_actions()); labels.append(info["label"])
        names.append(options_of(env, legal[-1]))
    return prompts, legal, torch.tensor(labels), names


def ce_step(policy: LogitPolicy, optimizer: torch.optim.Optimizer, env_fn: Callable[[], GameEnv], seeds: Sequence[int],
            grad_clip: float = 1.0, label_smoothing: float = 0.0) -> dict[str, float]:
    prompts, legal, labels, names = labelled_batch(env_fn, seeds)
    logits = masked_logits(policy_logits(policy, prompts, legal, names).float(), legal)
    loss = torch.nn.functional.cross_entropy(logits.masked_fill(~torch.isfinite(logits), -1e9), labels,
                                             label_smoothing=label_smoothing)
    optimizer.zero_grad()
    loss.backward()
    torch.nn.utils.clip_grad_norm_([p for g in optimizer.param_groups for p in g["params"]], grad_clip)
    optimizer.step()
    acc = (logits.detach().argmax(-1) == labels).float().mean().item()
    return {"loss": loss.item(), "accuracy": acc}
