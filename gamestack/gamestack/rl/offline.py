"""Learning from logged decisions (offline, "passive"): no environment access, no labels.

A log record is ``(prompt, legal, chosen, outcome)``: some earlier policy picked ``chosen`` and we only
know whether that turned out right (``outcome`` 1) or wrong (0), e.g. a reviewer confirmed or rejected
an automated decision. Training uses a strictly proper *binary* score on the chosen option's
probability (log loss): ``-log p(chosen)`` when right, ``-log(1 - p(chosen))`` when wrong. Its expected
value is minimised by the true probability that the chosen option is right, so the head stays
calibrated without ever seeing the correct label of a wrong decision.

Records whose chosen action was very unlikely under the logging policy are under-represented; pass
``propensity`` (the logging policy's probability of ``chosen``) to re-weight by 1 / propensity
(clipped), as in standard off-policy learning.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Sequence

import torch

from gamestack.core import GameEnv
from gamestack.rl.policy import LogitPolicy, masked_logits, options_of, policy_logits, sample
from gamestack.rl.rollout import prompt_of


@dataclass
class Record:
    prompt: str
    legal: list[int]
    chosen: int
    outcome: float          # 1 right, 0 wrong (or a probability of being right)
    propensity: float = 1.0
    names: list[str] = field(default_factory=list)   # option names (needed by option-scoring policies)


@torch.no_grad()
def log_decisions(env_fn: Callable[[], GameEnv], behaviour: LogitPolicy, seeds: Sequence[int],
                  temperature: float = 1.0) -> list[Record]:
    """Simulate a decision log: ``behaviour`` decides once per seed, the env says right or wrong."""
    envs, prompts, legal, names = [], [], [], []
    for s in seeds:
        env = env_fn()
        env.reset(seed=s)
        envs.append(env); prompts.append(prompt_of(env)); legal.append(env.legal_actions())
        names.append(options_of(env, legal[-1]))
    logits = masked_logits(policy_logits(behaviour, prompts, legal, names).float(), legal)
    probs = torch.softmax(logits / temperature, -1)
    actions = sample(logits, temperature).tolist()
    out = []
    for env, p, lg, nm, a, pr in zip(envs, prompts, legal, names, actions, probs):
        _, r, *_ = env.step(a)
        out.append(Record(p, lg, a, 1.0 if r > 0 else 0.0, float(pr[a]), nm))
    return out


def offline_step(policy: LogitPolicy, optimizer: torch.optim.Optimizer, records: Sequence[Record],
                 max_weight: float = 10.0, grad_clip: float = 1.0) -> dict[str, float]:
    prompts = [r.prompt for r in records]
    logits = masked_logits(policy_logits(policy, prompts, [r.legal for r in records], [r.names for r in records]).float(),
                           [r.legal for r in records])
    logp = torch.log_softmax(logits, -1)
    chosen = torch.tensor([r.chosen for r in records])
    y = torch.tensor([r.outcome for r in records])
    w = torch.tensor([min(1.0 / max(r.propensity, 1e-6), max_weight) for r in records])
    w = w / w.mean()
    lp = logp.gather(1, chosen[:, None])[:, 0]
    log1m = torch.log1p(-lp.exp().clamp(max=1 - 1e-6))
    loss = -(w * (y * lp + (1 - y) * log1m)).mean()
    optimizer.zero_grad()
    loss.backward()
    torch.nn.utils.clip_grad_norm_([p for g in optimizer.param_groups for p in g["params"]], grad_clip)
    optimizer.step()
    return {"loss": loss.item(), "logged_success": y.mean().item()}
