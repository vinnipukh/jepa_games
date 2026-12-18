"""Multi-turn RL for decision models in active environments (the agent's actions change the state).

Each step the policy scores the legal options; an action is sampled from that distribution; the env
moves on. Credit for rewards that arrive later is assigned with TD(lambda) returns:

    G_t = r_t + gamma * ((1 - lambda) * V(s_{t+1}) + lambda * G_{t+1})

``lambda = 1`` (the default, as on the Laya model card: "TD(lambda=1.0) over prefix slices") needs no value
function: G_t is the discounted return-to-go. ``lambda < 1`` needs ``value_fn(prompts) -> Tensor[B]``.
The baseline is the group mean of G_t at the same step index over the episodes of the same seed that
reached that step (GRPO-style, no critic needed).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Callable, Sequence

import torch

from gamestack.core import GameEnv
from gamestack.rl.policy import LogitPolicy, masked_logits, policy_logits
from gamestack.rl.rollout import Episode, collect


def lambda_returns(rewards: Sequence[float], values: Sequence[float] | None = None, gamma: float = 1.0,
                   lam: float = 1.0) -> list[float]:
    """TD(lambda) returns for one finished episode. ``values[t]`` = V(s_t); the value after the last step is 0."""
    if lam < 1.0 and values is None:
        raise ValueError("lambda < 1 needs values")
    out, g = [0.0] * len(rewards), 0.0
    for t in reversed(range(len(rewards))):
        v_next = values[t + 1] if values is not None and t + 1 < len(rewards) else 0.0
        g = rewards[t] + gamma * ((1 - lam) * v_next + lam * g)
        out[t] = g
    return out


@dataclass
class MultiTurnConfig:
    group_size: int = 8
    gamma: float = 1.0
    lam: float = 1.0
    max_steps: int = 50
    temperature: float = 1.0
    entropy: float = 0.0
    grad_clip: float = 1.0


def multiturn_step(policy: LogitPolicy, optimizer: torch.optim.Optimizer, env_fn: Callable[[], GameEnv],
                   seeds: Sequence[int], cfg: MultiTurnConfig = MultiTurnConfig(),
                   value_fn: Callable[[Sequence[str]], torch.Tensor] | None = None) -> dict[str, float]:
    eps: list[Episode] = collect(env_fn, policy, list(seeds), cfg.group_size, cfg.max_steps, cfg.temperature)
    returns = []
    for e in eps:
        values = None
        if cfg.lam < 1.0:
            if value_fn is None:
                raise ValueError("lam < 1 needs value_fn")
            with torch.no_grad():
                values = value_fn([s.prompt for s in e.steps]).float().tolist()
        returns.append(lambda_returns([s.reward for s in e.steps], values, cfg.gamma, cfg.lam))
    # per (group, step index) baseline
    sums: dict[tuple[int, int], list[float]] = defaultdict(list)
    for e, g in zip(eps, returns):
        for t, v in enumerate(g):
            sums[(e.group, t)].append(v)
    prompts, legal, actions, adv, names = [], [], [], [], []
    for e, g in zip(eps, returns):
        for t, (s, v) in enumerate(zip(e.steps, g)):
            b = sum(sums[(e.group, t)]) / len(sums[(e.group, t)])
            prompts.append(s.prompt); legal.append(s.legal); actions.append(s.action); adv.append(v - b); names.append(s.names)
    logits = masked_logits(policy_logits(policy, prompts, legal, names).float(), legal) / cfg.temperature
    logp_all = torch.log_softmax(logits, -1)
    logp = logp_all.gather(1, torch.tensor(actions)[:, None])[:, 0]
    loss = -(torch.tensor(adv) * logp).mean()
    if cfg.entropy > 0:
        p = logp_all.exp()
        ent = -(p * logp_all.masked_fill(~torch.isfinite(logp_all), 0.0)).sum(-1).mean()
        loss = loss - cfg.entropy * ent
    optimizer.zero_grad()
    loss.backward()
    torch.nn.utils.clip_grad_norm_([q for gr in optimizer.param_groups for q in gr["params"]], cfg.grad_clip)
    optimizer.step()
    rets = torch.tensor([e.ret for e in eps])
    return {"loss": loss.item(), "mean_return": rets.mean().item(), "mean_len": sum(len(e.steps) for e in eps) / len(eps)}
