import copy

import pytest

torch = pytest.importorskip("torch")

from gamestack import make
from gamestack.rl import modes
from gamestack.rl.models import EncoderWithHead
from gamestack.rl.rlcd import RLCDConfig, rlcd_step

KW = dict(task="topic", n_classes=4, noise=0.35)


def _train(model, params, steps=40, cfg=RLCDConfig(), ref=None):
    opt = torch.optim.Adam(params, lr=0.05)
    out = None
    for s in range(steps):
        out = rlcd_step(model, opt, lambda: make("classify", **KW), range(s * 16, s * 16 + 16), cfg, ref)
    return out


def test_head_only_freezes_encoder_and_still_learns():
    torch.manual_seed(0)
    m = EncoderWithHead(4)
    enc_before = m.encoder.weight.detach().clone()
    params = modes.head_only(m)
    assert modes.count(params) < modes.count(m.parameters())
    stats = _train(m, params, steps=150)
    assert torch.equal(m.encoder.weight, enc_before)
    assert stats["accuracy"] > 0.6  # random init encoder + trained head still learns a lot


def test_head_only_rejects_models_without_matching_names():
    with pytest.raises(ValueError):
        modes.head_only(torch.nn.Linear(3, 3), head_names=("nothing",))


def test_lora_trains_only_adapters_and_named_modules():
    pytest.importorskip("peft")
    torch.manual_seed(0)
    m = EncoderWithHead(4)
    frozen = {k: v.detach().clone() for k, v in m.state_dict().items()}
    pm, params = modes.lora(m, target_modules=["head.0"], r=4)
    assert 0 < modes.count(params) < modes.count(pm.parameters())
    _train(pm, params, steps=20)
    base = pm.get_base_model()
    assert torch.equal(base.encoder.weight, frozen["encoder.weight"])
    assert torch.equal(base.head[2].weight, frozen["head.2.weight"])


def test_kl_keeps_policy_near_reference():
    torch.manual_seed(0)
    a = EncoderWithHead(4)
    b = copy.deepcopy(a)
    ref = copy.deepcopy(a).eval()
    free = _train(a, modes.full(a), steps=40, cfg=RLCDConfig(beta=0.0), ref=ref)
    tied = _train(b, modes.full(b), steps=40, cfg=RLCDConfig(beta=5.0), ref=ref)
    # measure KL to the reference after training on fresh prompts
    probe = lambda m: torch.log_softmax(m([f"Text: {make('classify', **KW).reset(seed=s)[0]}" for s in range(500, 600)]), -1)  # noqa: E731
    with torch.no_grad():
        kl = lambda m: (probe(m).exp() * (probe(m) - probe(ref))).sum(-1).mean().item()  # noqa: E731
        assert kl(b) < kl(a) / 2, (kl(a), kl(b))
    assert tied["kl"] >= 0 and free["kl"] == 0.0


def test_beta_without_reference_is_an_error():
    m = EncoderWithHead(4)
    with pytest.raises(ValueError):
        _train(m, modes.full(m), steps=1, cfg=RLCDConfig(beta=1.0))
