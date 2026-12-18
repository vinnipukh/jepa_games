"""Laya (convaiinnovations/laya) as a trainable option-scoring policy.

Laya's ``Agent.predict`` returns probabilities rounded to 4 decimals and no logits, so it cannot be
trained through. This adapter uses the pieces Laya's own fine-tuning uses (``laya.train``:
``load_checkpoint``, ``to_internal``, ``encode_state``, ``make_item``, ``encode_item``, ``_forward``;
``laya.common.collate_items``), read from the ``laya`` 0.6.0 sdist (Apache-2.0). Each env decision
becomes one Laya ``choice`` question: instructions = the env's action prompt, state = the env's text
observation, criteria = the legal actions' names. The returned tensor holds differentiable
per-option logits at the actions' ids and ``-inf`` elsewhere, so every trainer in ``gamestack.rl``
(GRPO, RLCD, supervised, offline, multi-turn) can update Laya's weights.

Not verified against the real package in this repository's CI (installing it was not possible in
the session that wrote this). Assumptions to check on first real use: options are scored in the
order of ``criteria`` (canonical order, no shuffle), and ``rl_agent_config.json`` holds ``max_len`` /
``head_max_len`` (fallbacks 512 / 192 as documented on the model card).

Weights: Laya's parameters are ``encoder.*`` (ModernBERT) and the decision head (the rest). Use
``gamestack.rl.modes.all_but(policy.model, ["encoder."])`` for head-only training (Laya's own
``freeze_encoder=True``), ``modes.full`` for everything.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Mapping, Sequence

import torch
from torch import Tensor


def _laya_backend() -> SimpleNamespace:
    import laya.common as common
    import laya.train as train

    return SimpleNamespace(load_checkpoint=train.load_checkpoint, to_internal=train.to_internal,
                           encode_state=train.encode_state, make_item=train.make_item,
                           encode_item=train.encode_item, forward=train._forward,
                           collate_items=common.collate_items)


class LayaPolicy(torch.nn.Module):
    """``policy(prompts, options=[{action_id: name}, ...]) -> Tensor[B, n_actions]``."""

    needs_options = True

    def __init__(self, model_dir: str | None = None, n_actions: int = 0, device: str = "cpu",
                 detach_encoder: bool = False, backend: SimpleNamespace | None = None, model=None, tok=None,
                 cfg: Mapping | None = None):
        super().__init__()
        self.b = backend or _laya_backend()
        if model is None:
            model, tok, cfg = self.b.load_checkpoint(model_dir)
        self.model, self.tok, self.cfg = model.to(device), tok, dict(cfg or {})
        self.n_actions, self.device, self.detach_encoder = n_actions, torch.device(device), detach_encoder
        self.max_len = int(self.cfg.get("max_len", 512))
        self.head_max_len = int(self.cfg.get("head_max_len", 192))

    def _item(self, prompt: str, options: Mapping[int, str]):
        names = list(options.values())
        if len(set(names)) != len(names):
            raise ValueError(f"option names must be unique for Laya, got {names}")
        instructions, _, state = prompt.partition("\n\n")     # gamestack prompt = action prompt + "\n\n" + observation
        q = self.b.to_internal("decision", {"type": "choice", "instructions": instructions.strip() or "Choose one option.",
                                            "criteria": {n: n for n in names}})
        state_ids = self.b.encode_state(self.tok, state or prompt, self.max_len)
        item, why = self.b.make_item(self.tok, q, [0.0] * len(names), state_ids, self.head_max_len, self.max_len)
        if item is None:
            raise ValueError(f"Laya cannot score these {len(names)} options ({why}); raise head_max_len or "
                             "use an env with fewer / shorter option names")
        return self.b.encode_item(self.tok, item, self.max_len, self.head_max_len)

    def forward(self, prompts: Sequence[str], options: Sequence[Mapping[int, str]]) -> Tensor:
        items = [self._item(p, o) for p, o in zip(prompts, options)]
        batch = self.b.collate_items([items], self.tok.pad_token_id)
        slot_logits = self.b.forward(self.model, batch, self.device, False, self.detach_encoder)  # [B, k_max]
        n = self.n_actions or (max(max(o) for o in options) + 1)
        rows = []
        for i, opts in enumerate(options):
            row = torch.full((n,), float("-inf"), device=slot_logits.device)
            ids = torch.tensor(list(opts.keys()), device=slot_logits.device)
            rows.append(row.index_put((ids,), slot_logits[i, : len(ids)]))
        return torch.stack(rows)
