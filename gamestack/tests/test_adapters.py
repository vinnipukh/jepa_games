"""Adapters for external code, tested against stubs with the same API as the real packages
(laya 0.6.0 sdist: laya.train / laya.common; agentick: agentick.make / AgentickEnv)."""

import sys
import types

import numpy as np
import pytest
from gymnasium import spaces

torch = pytest.importorskip("torch")

from gamestack import make
from gamestack.rl import modes
from gamestack.rl.laya_policy import LayaPolicy
from gamestack.rl.models import stable_hash
from gamestack.rl.rlcd import RLCDConfig, rlcd_step
from gamestack.rl.calibration import predict_probs


# ---- Laya stub ------------------------------------------------------------------------------
class Tok:
    pad_token_id = 0

    def ids(self, text):
        return [stable_hash(w) % 997 + 1 for w in text.split()]


class StubLayaModel(torch.nn.Module):
    """Same call shape as Laya's model inside ``_forward``: scores option markers against the state."""

    def __init__(self):
        super().__init__()
        self.encoder = torch.nn.Embedding(1000, 16)      # "encoder.*" like Laya
        self.option_head = torch.nn.Linear(16, 16)

    def forward(self, input_ids, attention_mask, marker_pos, marker_mask):
        h = self.encoder(input_ids)                                        # [B, L, d]
        state = (h * attention_mask[..., None]).sum(1) / attention_mask.sum(1, keepdim=True)
        opt = torch.gather(h, 1, marker_pos[..., None].expand(-1, -1, h.shape[-1]))  # [B, K, d]
        return (self.option_head(opt) * state[:, None]).sum(-1).masked_fill(~marker_mask, -1e4)


def stub_backend():
    def to_internal(qid, q):
        assert q["type"] == "choice" and q["instructions"] and q["criteria"]
        return {"t": "choice", "options": list(q["criteria"])}

    def encode_state(tok, state, max_len):
        return tok.ids(state)[:max_len]

    def make_item(tok, q, target, state_ids, head_max_len, max_len=None):
        if len(target) != len(q["options"]):
            return None, "target_mismatch"
        return {"q": q, "state_ids": state_ids, "target": target, "qtype": 0, "k": len(target)}, None

    def encode_item(tok, item, max_len, head_max_len):
        ids = list(item["state_ids"])
        markers = []
        for name in item["q"]["options"]:
            markers.append(len(ids))
            ids += tok.ids(name)
        return {"ids": ids, "markers": markers, "qtype": 0, "target": item["target"]}

    def collate_items(batch, pad_id):
        items = [it for g in batch for it in g]
        L, K = max(len(i["ids"]) for i in items), max(len(i["markers"]) for i in items)
        ids = torch.full((len(items), L), pad_id); att = torch.zeros(len(items), L, dtype=torch.long)
        mpos = torch.zeros(len(items), K, dtype=torch.long); mmask = torch.zeros(len(items), K, dtype=torch.bool)
        for n, it in enumerate(items):
            ids[n, : len(it["ids"])] = torch.tensor(it["ids"]); att[n, : len(it["ids"])] = 1
            mpos[n, : len(it["markers"])] = torch.tensor(it["markers"]); mmask[n, : len(it["markers"])] = True
        return {"input_ids": ids, "attention_mask": att, "marker_pos": mpos, "marker_mask": mmask}

    def forward(model, batch, device, amp, detach_encoder):
        return model(batch["input_ids"], batch["attention_mask"], batch["marker_pos"], batch["marker_mask"]).float()

    return types.SimpleNamespace(load_checkpoint=None, to_internal=to_internal, encode_state=encode_state,
                                 make_item=make_item, encode_item=encode_item, forward=forward,
                                 collate_items=collate_items)


def laya_stub_policy(n_actions=4):
    torch.manual_seed(0)
    return LayaPolicy(n_actions=n_actions, backend=stub_backend(), model=StubLayaModel(), tok=Tok(),
                      cfg={"max_len": 256, "head_max_len": 64})


def test_laya_policy_maps_option_slots_to_action_ids():
    pol = laya_stub_policy(6)
    out = pol(["pick\n\nText: a b c"], options=[{4: "class1", 1: "class3"}])
    assert out.shape == (1, 6)
    assert torch.isinf(out[0, [0, 2, 3, 5]]).all() and torch.isfinite(out[0, [1, 4]]).all()
    with pytest.raises(ValueError):
        pol(["x\n\ny"], options=[{0: "same", 1: "same"}])


def test_laya_policy_trains_with_rlcd_and_head_only_freezes_encoder():
    kw = dict(task="topic", n_classes=4, noise=0.3)
    pol = laya_stub_policy(4)
    enc = pol.model.encoder.weight.detach().clone()
    params = modes.all_but(pol.model, ["encoder."])
    opt = torch.optim.Adam(params, lr=0.05)
    for s in range(1):
        rlcd_step(pol, opt, lambda: make("classify", **kw), range(16), RLCDConfig(group_size=4))
    assert torch.equal(pol.model.encoder.weight, enc)
    # full training learns the task through the adapter
    pol = laya_stub_policy(4)
    opt = torch.optim.Adam(modes.full(pol.model), lr=0.03)
    for s in range(120):
        rlcd_step(pol, opt, lambda: make("classify", **kw), range(s * 16, s * 16 + 16), RLCDConfig(group_size=4))
    logits, y = predict_probs(pol, lambda: make("classify", **kw), range(70_000, 70_300))
    assert (logits.argmax(-1) == y).float().mean() > 0.8


def test_plain_policy_without_names_still_works():
    from gamestack.rl.policy import policy_logits

    pol = laya_stub_policy()
    with pytest.raises(ValueError):
        policy_logits(pol, ["a"], [[0]], None)


# ---- Agentick stub --------------------------------------------------------------------------
class _ActionSpaceObj:
    NAMES = ["noop", "move up", "move down", "move left", "move right"]

    def get_action_name(self, i):
        return self.NAMES[i]


class _StubAgentickEnv:
    def __init__(self, task, difficulty, render_mode, reward_mode):
        assert render_mode == "language"
        self.action_space_obj = _ActionSpaceObj()
        self.action_space = spaces.Discrete(5)
        self.observation_space = spaces.Text(max_length=1000)

    def reset(self, seed=None, options=None):
        self.pos, self.goal, self.t = 0, 3, 0
        return self.get_text_observation(), {}

    def get_valid_actions(self):
        return np.array([1, 0, 0, int(self.pos > 0), 1])

    def get_text_observation(self):
        return f"You are at {self.pos}. Goal at {self.goal}."

    def step(self, a):
        self.t += 1
        self.pos += {3: -1, 4: 1}.get(a, 0)
        done = self.pos == self.goal
        return self.get_text_observation(), float(done), done, self.t >= 20, {"success": done}


def test_agentick_adapter_with_stub(monkeypatch):
    mod = types.ModuleType("agentick")
    mod.make = lambda task, difficulty, render_mode, reward_mode, **kw: _StubAgentickEnv(task, difficulty, render_mode, reward_mode)
    monkeypatch.setitem(sys.modules, "agentick", mod)
    env = make("agentick", task="GoToGoal-v0")
    obs, _ = env.reset(seed=0)
    assert "Goal" in env.text_observation()
    assert env.legal_actions() == [0, 4] and env.action_name(4) == "move_right"
    assert env.parse_action("I will move_right now") == 4
    assert env.step(3)[4].get("illegal")  # masked out by get_valid_actions
    for _ in range(3):
        _, r, term, trunc, _ = env.step(4)
    assert term and r == 1.0
    assert env.step(4)[4].get("illegal")  # after the end every action is illegal


def test_multiturn_training_runs_on_real_agentick():
    pytest.importorskip("agentick")
    from gamestack.rl.models import BagOfWords
    from gamestack.rl.multiturn import MultiTurnConfig, multiturn_step

    env = make("agentick", task="GoToGoal-v0", difficulty="easy")
    m = BagOfWords(env.action_space.n)
    opt = torch.optim.Adam(m.parameters(), lr=0.01)
    out = multiturn_step(m, opt, lambda: make("agentick", task="GoToGoal-v0", difficulty="easy"), range(2),
                         MultiTurnConfig(group_size=2, max_steps=30))
    assert out["mean_len"] >= 1 and out["loss"] == out["loss"]
