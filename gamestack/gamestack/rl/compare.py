"""Compare training methods for a decision model on one task, on held-out seeds.

Rows: ``untrained``, ``temperature`` (untrained + post-hoc temperature fitted on a calibration split),
``supervised`` (cross-entropy), ``rlcd`` (proper-scoring RL), each optionally + temperature.
Columns: accuracy, Brier, NLL, ECE. ECE alone cannot rank methods (a constant base-rate predictor has
ECE 0), so read it together with Brier and NLL.

Train, calibration and test seeds are disjoint ranges, so a result can be re-checked later with the
same seeds. ``model_fn`` builds a fresh model for each method (same initialisation via ``torch_seed``).
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Callable

import torch

from gamestack import make
from gamestack.rl.calibration import brier, ece, fit_temperature, nll, predict_probs
from gamestack.rl.rlcd import RLCDConfig, rlcd_step
from gamestack.rl.supervised import ce_step

TRAIN0, CAL0, TEST0 = 0, 1_000_000, 2_000_000


@dataclass
class CompareConfig:
    steps: int = 100
    batch: int = 16              # prompts per step (RLCD samples group_size per prompt)
    lr: float = 0.05
    n_cal: int = 300
    n_test: int = 500
    torch_seed: int = 0
    rlcd: RLCDConfig = field(default_factory=RLCDConfig)
    methods: tuple[str, ...] = ("untrained", "supervised", "rlcd")


def _metrics(probs, labels) -> dict[str, float]:
    return {"accuracy": (probs.argmax(-1) == labels).float().mean().item(), "brier": brier(probs, labels),
            "nll": nll(probs, labels), "ece": ece(probs, labels)}


def _evaluate(model, env_fn, cfg: CompareConfig, name: str) -> list[dict]:
    cal_logits, cal_y = predict_probs(model, env_fn, range(CAL0, CAL0 + cfg.n_cal))
    t = fit_temperature(cal_logits, cal_y)
    logits, y = predict_probs(model, env_fn, range(TEST0, TEST0 + cfg.n_test))
    return [{"method": name, "temperature": 1.0, **_metrics(torch.softmax(logits, -1), y)},
            {"method": f"{name} + temperature", "temperature": t, **_metrics(torch.softmax(logits / t, -1), y)}]


def compare(game: str, kwargs: dict, model_fn: Callable[[int], torch.nn.Module], cfg: CompareConfig = CompareConfig(),
            params_fn: Callable[[torch.nn.Module], list] | None = None) -> list[dict]:
    """``model_fn(n_actions)`` -> a LogitPolicy module. ``params_fn(model)`` picks the trained
    parameters (default: all), e.g. ``gamestack.rl.modes.head_only``."""
    env_fn = lambda: make(game, **kwargs)  # noqa: E731
    n_actions = env_fn().action_space.n
    torch.manual_seed(cfg.torch_seed)
    base = model_fn(n_actions)
    rows: list[dict] = []
    for method in cfg.methods:
        model = copy.deepcopy(base)
        params = params_fn(model) if params_fn else list(model.parameters())
        if method != "untrained":
            opt = torch.optim.Adam(params, lr=cfg.lr)
            torch.manual_seed(cfg.torch_seed + 1)
            for step in range(cfg.steps):
                seeds = list(range(TRAIN0 + step * cfg.batch, TRAIN0 + (step + 1) * cfg.batch))
                if method == "supervised":
                    ce_step(model, opt, env_fn, seeds)
                elif method == "rlcd":
                    rlcd_step(model, opt, env_fn, seeds, cfg.rlcd)
                else:
                    raise ValueError(method)
        rows += _evaluate(model, env_fn, cfg, method)
    return rows


def to_markdown(rows: list[dict], title: str = "") -> str:
    lines = [f"### {title}", ""] if title else []
    lines += ["| method | T | accuracy | Brier | NLL | ECE |", "|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['method']} | {r['temperature']:.2f} | {r['accuracy']:.3f} | {r['brier']:.3f} | {r['nll']:.3f} | {r['ece']:.3f} |")
    return "\n".join(lines)


def main() -> None:
    import argparse
    import json

    from gamestack.rl.models import BagOfWords, EncoderWithHead

    ap = argparse.ArgumentParser(description="Compare untrained / supervised / RLCD (+ temperature) on held-out seeds.")
    ap.add_argument("--game", default="classify")
    ap.add_argument("--kwargs", default='{"task": "topic", "n_classes": 4, "noise": 0.35}')
    ap.add_argument("--model", choices=["bow", "encoder_head"], default="bow")
    ap.add_argument("--steps", type=int, default=100)
    ap.add_argument("--mode", choices=["full", "head_only"], default="full", help="which weights training updates")
    ap.add_argument("--out", help="write the markdown table here (e.g. reports/compare_topic.md)")
    a = ap.parse_args()
    model_fn = {"bow": BagOfWords, "encoder_head": EncoderWithHead}[a.model]
    from gamestack.rl import modes

    params_fn = {"full": modes.full, "head_only": modes.head_only}[a.mode]
    rows = compare(a.game, json.loads(a.kwargs), model_fn, CompareConfig(steps=a.steps), params_fn)
    md = to_markdown(rows, f"{a.game} {a.kwargs} model={a.model} mode={a.mode} steps={a.steps}")
    print(md)
    if a.out:
        with open(a.out, "w") as f:
            f.write(md + "\n")


if __name__ == "__main__":
    main()
