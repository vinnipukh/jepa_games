"""Which weights RL updates: the whole model, only the decision head, or LoRA adapters.

* ``full``: every parameter (for Laya's classic encoder: all ~421M).
* ``head_only``: freeze the encoder, train the decision head (Laya: the 2 transformer layers, the
  option scorer, the act/escalate head). Cheap, and the encoder's general knowledge cannot drift.
* ``lora``: small low-rank adapters on chosen linear layers (+ optionally the head), via ``peft``.

Each function returns the list of trainable parameters to hand to the optimizer, and sets
``requires_grad`` so frozen weights get no gradients at all.
"""

from __future__ import annotations

from typing import Iterable

import torch

# Names that usually mark the decision head in Hugging Face and Laya-style models.
DEFAULT_HEAD_NAMES = ("head", "classifier", "score", "decision", "option", "pooler")


def full(model: torch.nn.Module) -> list[torch.nn.Parameter]:
    for p in model.parameters():
        p.requires_grad_(True)
    return list(model.parameters())


def head_only(model: torch.nn.Module, head_names: Iterable[str] = DEFAULT_HEAD_NAMES) -> list[torch.nn.Parameter]:
    """Train parameters whose name contains one of ``head_names`` (a path component), freeze the rest."""
    head_names = tuple(head_names)
    trainable = []
    for name, p in model.named_parameters():
        parts = name.split(".")
        is_head = any(any(h in part for h in head_names) for part in parts)
        p.requires_grad_(is_head)
        if is_head:
            trainable.append(p)
    if not trainable:
        raise ValueError(f"no parameter name matches {head_names}; pass head_names explicitly "
                         f"(names look like: {[n for n, _ in list(model.named_parameters())[:5]]})")
    return trainable


def lora(model: torch.nn.Module, target_modules: list[str], r: int = 8, alpha: int = 16, dropout: float = 0.0,
         train_modules: list[str] | None = None):
    """Wrap ``model`` with LoRA adapters on ``target_modules`` (linear layer names, e.g. ``["query", "value"]``
    for BERT). ``train_modules`` are kept fully trainable too (e.g. the decision head). Returns
    ``(peft_model, trainable_params)``; use ``peft_model`` as the policy from then on."""
    from peft import LoraConfig, get_peft_model

    cfg = LoraConfig(r=r, lora_alpha=alpha, lora_dropout=dropout, target_modules=target_modules,
                     modules_to_save=train_modules)
    peft_model = get_peft_model(model, cfg)
    return peft_model, [p for p in peft_model.parameters() if p.requires_grad]


def count(params: Iterable[torch.nn.Parameter]) -> int:
    return sum(p.numel() for p in params)


def all_but(model: torch.nn.Module, frozen_prefixes: Iterable[str]) -> list[torch.nn.Parameter]:
    """Freeze parameters whose name starts with one of ``frozen_prefixes``, train the rest.
    Laya head-only (its own ``freeze_encoder=True``): ``all_but(policy.model, ["encoder."])``."""
    frozen_prefixes = tuple(frozen_prefixes)
    trainable = []
    for name, p in model.named_parameters():
        keep = not name.startswith(frozen_prefixes)
        p.requires_grad_(keep)
        if keep:
            trainable.append(p)
    return trainable
