# gamestack

One API over many games, for RL agents, JEPA world models and LLMs.

```python
from gamestack import make, MixEnv, list_games
env = make("chess", opponent="greedy")
obs, info = env.reset(seed=0)             # Gymnasium: discrete actions, numpy observations
print(env.text_observation(), env.action_prompt())
obs, r, term, trunc, info = env.step_text("e2e4")   # LLM reply -> action

mix = MixEnv({"sudoku": 1, "uno": 1, "go": 1})      # a different game every episode, text only
prompt, info = mix.reset(seed=0)
```

| Game | Source | Status |
|---|---|---|
| `water_sort` | repo Rust core (`jepa_water_sort`) | done |
| `sudoku` (4/6/9) | own | done |
| `flappy` | own | done |
| `pointer_chase`, `pointer_gui` | own | done |
| `chess` | python-chess | done |
| `go` (5/7/9) | own | done |
| `uno` | own | done |
| `classify` (topic / majority / parity / ordinal / compose, or any HF dataset) | own | done |
| `agentick` (37 grid-world tasks) | [roger-creus/agentick](https://github.com/roger-creus/agentick), MIT, optional install (`.[agentick]`) | done, tested on the real package (0.1.0) |
| `crafter` (Minecraft-like) | crafter | done |
| `openfront` clone | own | planned |
| `openfront` real engine | OpenFrontIO (AGPL, external process) | planned |
| `minecraft` real / `horizon` | MineDojo / Mineflayer / horizon-rust | planned |

## Setup and tests

```bash
cd gamestack && uv venv --python 3.12 && uv pip install -e '.[all,test]'
python -m pytest                                  # water_sort is skipped without the native module
# with Water Sort: from python/ run `maturin develop --release`, then PYTHONPATH=gamestack pytest
```

Add a game: subclass `GameEnv` (`gamestack/core.py`), register it in `gamestack/registry.py`, and the contract tests pick it up.
See `docs/decisions.md` D23.

## Training a decision model (`gamestack.rl`)

Every env's discrete action space is a logit vector, so one interface serves a BERT-style classifier
(logits = head outputs) and an LLM (logits = log-probability of each action's text):

```python
from gamestack import make
from gamestack.rl.policy import HFClassifierPolicy, CausalLMPolicy
from gamestack.rl.grpo import GRPOConfig, grpo_step
policy = HFClassifierPolicy(bert_with_num_labels_4, tokenizer)          # or CausalLMPolicy(lm, tok, env.action_names(), n)
opt = torch.optim.AdamW(policy.parameters(), lr=2e-5)
grpo_step(policy, opt, lambda: make("classify", task="topic", n_classes=4), seeds, GRPOConfig())
```

`python -m gamestack.rl.calibrate --game classify --grid '[{"noise":0.2},{"noise":0.7}]'` prints pass rates per
setting, to keep tasks a model solves sometimes (10 to 90 %). Real data: `ClassificationEnv.from_hf("ag_news", text_col="text")`.
RL extras: `pip install -e '.[rl,data]'`.

### Calibrated decisions (RLCD)

For models that must report honest probabilities (Laya-style decision engines), use `gamestack.rl.rlcd`: the policy
reports a distribution, Gaussian noise on the logits explores, the reward is a strictly proper scoring rule (log +
spherical, ranked probability score for the `ordinal` task), the update is REINFORCE with a group-mean baseline.
`gamestack.rl.calibration` has ECE, Brier, NLL, `fit_temperature` and selective accuracy at a target risk.

### More training tools (`gamestack.rl`)

| Module | What it does |
|---|---|
| `supervised` | cross-entropy baseline; every RL result should be compared with it |
| `compare` | `python -m gamestack.rl.compare`: untrained / supervised / RLCD, each + temperature; accuracy, Brier, NLL, ECE on fixed held-out seeds (re-checkable later) |
| `modes` | which weights train: `full`, `head_only`, `all_but(model, ["encoder."])` (Laya head-only), `lora` (peft) |
| `rlcd` | `beta` = exact KL to a reference model; mean baseline by default (std-normalised advantages caused overconfidence on unlearnable tasks) |
| `offline` | learn from logged decisions with right/wrong feedback only (proper binary score, clipped inverse propensity) |
| `curriculum` | move one env parameter easy -> hard to keep success inside a band |
| `multiturn` | active envs: TD(lambda) returns (lambda = 1 needs no critic), per-step group baseline |
| `laya_policy` | Laya as a trainable option scorer (per-option logits via `laya.train`); tested on a stub, not on the real package yet |

Option-scoring policies (Laya) set `needs_options = True` and receive `options=[{action_id: name}]`; all trainers pass them.
